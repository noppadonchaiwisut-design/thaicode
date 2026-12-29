//! Hardened HTTP/1.1 + TLS Client & SSRF Defense (`--allow-net` Default-Deny, DNS Pinning,
//! IP Canonicalization/Unmapping, Redirect Re-Check, and `rustls 0.23` Platform Verifier).

use std::net::{IpAddr, Ipv4Addr, SocketAddr, ToSocketAddrs};
use std::sync::Arc;
use std::time::Duration;
use http_body_util::{BodyExt, Full};
use hyper::body::Bytes;
use hyper::Request;
use hyper_util::rt::TokioIo;
use rustls::pki_types::ServerName;
use rustls_platform_verifier::BuilderVerifierExt;
use tc_core::error::Diagnostic;
use tc_core::host::{HttpRequestData, HttpResponseData};
use tc_core::SourceSpan;
use tokio::net::TcpStream;
use tokio_rustls::TlsConnector;

const MAX_RESPONSE_BYTES: usize = 10 * 1024 * 1024;
const MAX_REDIRECTS: usize = 5;

#[derive(Debug, Clone, Default)]
pub struct NetPolicy {
    pub allow_net: bool,
    /// Exact ASCII lowercase `host` or `host:port` allowlist entries.
    pub allowlist: Vec<String>,
}

impl NetPolicy {
    pub fn from_flag(allow_net: bool, list_csv: Option<&str>) -> Self {
        let mut allowlist = Vec::new();
        if let Some(csv) = list_csv {
            for item in csv.split(',') {
                let trimmed = item.trim().to_ascii_lowercase();
                if !trimmed.is_empty() {
                    allowlist.push(trimmed);
                }
            }
        }
        Self {
            allow_net: allow_net || !allowlist.is_empty(),
            allowlist,
        }
    }

    pub fn host_explicitly_allowed(&self, host_lower: &str, port: u16) -> bool {
        let with_port = format!("{}:{}", host_lower, port);
        self.allowlist.iter().any(|entry| entry == host_lower || entry == &with_port)
    }
}

/// Canonicalize/unmap IPv4-mapped (`::ffff:0:0/96`), NAT64 (`64:ff9b::/96`), and 6to4 (`2002::/16`),
/// then reject all non-global / private / loopback / link-local / IMDS / CGNAT addresses.
pub fn is_forbidden_ssrf_ip(ip: IpAddr) -> bool {
    match ip {
        IpAddr::V4(v4) => is_forbidden_v4(v4),
        IpAddr::V6(v6) => {
            if let Some(mapped) = v6.to_ipv4_mapped() {
                return is_forbidden_v4(mapped);
            }
            let segs = v6.segments();
            // NAT64 well-known prefix 64:ff9b::/96
            if segs[0] == 0x0064 && segs[1] == 0xff9b && segs[2] == 0 && segs[3] == 0 && segs[4] == 0 && segs[5] == 0 {
                let v4 = Ipv4Addr::new((segs[6] >> 8) as u8, segs[6] as u8, (segs[7] >> 8) as u8, segs[7] as u8);
                return is_forbidden_v4(v4);
            }
            // 6to4 prefix 2002::/16
            if segs[0] == 0x2002 {
                let v4 = Ipv4Addr::new((segs[1] >> 8) as u8, segs[1] as u8, (segs[2] >> 8) as u8, segs[2] as u8);
                return is_forbidden_v4(v4);
            }
            v6.is_loopback()
                || v6.is_unspecified()
                || v6.is_multicast()
                || (segs[0] & 0xfe00) == 0xfc00 // Unique local fc00::/7
                || (segs[0] & 0xffc0) == 0xfe80 // Link-local fe80::/10
                || (segs[0] == 0x2001 && segs[1] == 0x0db8) // Documentation
        }
    }
}

fn is_forbidden_v4(v4: Ipv4Addr) -> bool {
    let o = v4.octets();
    v4.is_loopback()
        || v4.is_private()
        || v4.is_link_local() // 169.254.0.0/16 (incl. AWS/GCP/Azure IMDS 169.254.169.254)
        || v4.is_broadcast()
        || v4.is_unspecified()
        || v4.is_multicast()
        || (o[0] == 100 && (o[1] & 0xC0) == 64) // CGNAT 100.64.0.0/10
        || (o[0] == 192 && o[1] == 0 && o[2] == 0) // IETF protocol assignments
        || (o[0] == 198 && (o[1] == 18 || o[1] == 19)) // Benchmark
        || o[0] >= 240 // Reserved
}

/// Resolve and validate a target URL against `NetPolicy`, returning pinned `SocketAddr`s (anti-DNS-Rebinding).
pub fn resolve_and_validate_target(
    url: &str,
    policy: &NetPolicy,
    sp: SourceSpan,
) -> Result<(bool, String, u16, String, Vec<SocketAddr>), Diagnostic> {
    if !policy.allow_net {
        return Err(Diagnostic::new(
            "E581",
            "stdlib",
            "ไม่ได้รับอนุญาตให้ใช้เครือข่าย (ขาดแฟล็ก --allow-net)",
            "เพิ่มแฟล็ก --allow-net หรือ --allow-net=<host:port> เมื่อรัน thc run",
        )
        .with_span(None, sp)
        .with_meta("web", "net_permission_denied", false));
    }

    let (is_https, rest) = if let Some(r) = url.strip_prefix("https://") {
        (true, r)
    } else if let Some(r) = url.strip_prefix("http://") {
        (false, r)
    } else {
        return Err(Diagnostic::new("E570", "stdlib", "URL ต้องเป็น http:// หรือ https://", "").with_span(None, sp));
    };

    let (authority, path_and_query) = match rest.find('/') {
        Some(idx) => (&rest[..idx], &rest[idx..]),
        None => (rest, "/"),
    };
    if authority.is_empty() || authority.contains('@') {
        return Err(Diagnostic::new("E570", "stdlib", "รูปแบบ authority ใน URL ไม่ถูกต้อง", "").with_span(None, sp));
    }

    let (host_raw, port) = if authority.starts_with('[') {
        let close = authority.find(']').ok_or_else(|| Diagnostic::new("E570", "stdlib", "IPv6 URL ไม่สมบูรณ์", "").with_span(None, sp))?;
        let h = &authority[1..close];
        let p = if let Some(ps) = authority[close.saturating_add(1)..].strip_prefix(':') {
            ps.parse::<u16>().map_err(|_| Diagnostic::new("E570", "stdlib", "พอร์ตใน URL ไม่ถูกต้อง", "").with_span(None, sp))?
        } else if is_https {
            443
        } else {
            80
        };
        (h, p)
    } else if let Some((h, ps)) = authority.rsplit_once(':') {
        let p = ps.parse::<u16>().map_err(|_| Diagnostic::new("E570", "stdlib", "พอร์ตใน URL ไม่ถูกต้อง", "").with_span(None, sp))?;
        (h, p)
    } else {
        (authority, if is_https { 443 } else { 80 })
    };

    let host_lower = host_raw.to_ascii_lowercase();

    // Reject alternate numeric IP encodings (octal/hex/single-integer like 0x7f000001 or 2130706433)
    if host_lower.bytes().all(|b| b.is_ascii_digit())
        || host_lower.starts_with("0x")
        || host_lower.split('.').all(|seg| !seg.is_empty() && seg.bytes().all(|b| b.is_ascii_digit() || b == b'x'))
            && host_lower.parse::<Ipv4Addr>().is_err()
    {
        return Err(Diagnostic::new("E572", "stdlib", format!("ปฏิเสธรูปแบบ IP แฝง (SSRF guard): {}", host_raw), "").with_span(None, sp));
    }

    // OWASP Case 1: Strict allowlist check BEFORE any DNS query
    if !policy.allowlist.is_empty() {
        if !policy.host_explicitly_allowed(&host_lower, port) {
            return Err(Diagnostic::new(
                "E572",
                "stdlib",
                format!("โฮสต์ \"{}:{}\" ไม่อยู่ในรายการ --allow-net ที่อนุญาต", host_lower, port),
                "ระบุโฮสต์ที่ต้องการใน --allow-net=<host:port>",
            )
            .with_span(None, sp)
            .with_meta("web", "ssrf_not_in_allowlist", false));
        }
    }

    let addrs: Vec<SocketAddr> = (host_lower.as_str(), port)
        .to_socket_addrs()
        .map_err(|e| Diagnostic::new("E571", "stdlib", format!("ไม่สามารถแปลงชื่อโดเมน \"{}\": {}", host_lower, e), "").with_span(None, sp))?
        .collect();
    if addrs.is_empty() {
        return Err(Diagnostic::new("E571", "stdlib", format!("ไม่พบ IP สำหรับโดเมน \"{}\"", host_lower), "").with_span(None, sp));
    }

    // OWASP Case 2: When allowlist is empty (--allow-net open), check EVERY resolved A/AAAA IP!
    if policy.allowlist.is_empty() {
        for addr in &addrs {
            if is_forbidden_ssrf_ip(addr.ip()) {
                return Err(Diagnostic::new(
                    "E572",
                    "stdlib",
                    format!("การเชื่อมต่อสู่ {} ({}) ถูกบล็อกตามนโยบาย SSRF", host_lower, addr.ip()),
                    "ใช้เฉพาะ Public Global IP หรือระบุโฮสต์ใน --allow-net=<allowlist>",
                )
                .with_span(None, sp)
                .with_meta("web", "ssrf_blocked_ip", false));
            }
        }
    }

    Ok((is_https, host_lower, port, path_and_query.to_string(), addrs))
}

pub fn execute_http_blocking(req: HttpRequestData, policy: &NetPolicy) -> Result<HttpResponseData, Diagnostic> {
    let sp = SourceSpan::point(1, 1, 1, 0);
    if req.method == "__SERVE_CHECK__" {
        if !policy.allow_net {
            return Err(Diagnostic::new(
                "E581",
                "stdlib",
                "ไม่ได้รับอนุญาตให้เปิดเซิร์ฟเวอร์เครือข่าย (ขาดแฟล็ก --allow-net)",
                "เพิ่มแฟล็ก --allow-net เมื่อรัน thc run",
            )
            .with_span(None, sp));
        }
        return Ok(HttpResponseData { status: 200, headers: Vec::new(), body: Vec::new() });
    }

    let rt = tokio::runtime::Builder::new_current_thread()
        .enable_all()
        .build()
        .map_err(|e| Diagnostic::new("E575", "stdlib", format!("เริ่ม Tokio runtime ไม่สำเร็จ: {}", e), "").with_span(None, sp))?;

    rt.block_on(execute_http_async(req, policy, sp))
}

async fn execute_http_async(
    mut req: HttpRequestData,
    policy: &NetPolicy,
    sp: SourceSpan,
) -> Result<HttpResponseData, Diagnostic> {
    #[allow(deprecated)]
    let crypto_provider = Arc::new(rustls::crypto::ring::default_provider());
    let timeout = Duration::from_millis(req.timeout_ms.unwrap_or(15_000).clamp(500, 120_000));

    for _hop in 0..=MAX_REDIRECTS {
        let (is_https, host, port, path, pinned_addrs) = resolve_and_validate_target(&req.url, policy, sp)?;
        let target_addr = pinned_addrs[0];

        let tcp = tokio::time::timeout(timeout, TcpStream::connect(target_addr))
            .await
            .map_err(|_| Diagnostic::new("E574", "stdlib", "หมดเวลาในการเชื่อมต่อ HTTP", "").with_span(None, sp).with_meta("web", "http_timeout", true))?
            .map_err(|e| Diagnostic::new("E575", "stdlib", format!("เชื่อมต่อ TCP ไม่สำเร็จ: {}", e), "").with_span(None, sp).with_meta("web", "http_connect_err", true))?;

        let host_header = if (is_https && port == 443) || (!is_https && port == 80) {
            host.clone()
        } else {
            format!("{}:{}", host, port)
        };

        let mut builder = Request::builder()
            .method(req.method.as_str())
            .uri(path.as_str())
            .header("Host", host_header.as_str())
            .header("User-Agent", "ThaiCode/2.0.0")
            .header("Accept-Encoding", "identity"); // Disable unchecked automatic decompression bombs
        for (k, v) in &req.headers {
            builder = builder.header(k.as_str(), v.as_str());
        }
        let body_bytes = Bytes::from(req.body.clone().unwrap_or_default());
        let hyper_req = builder
            .body(Full::new(body_bytes))
            .map_err(|e| Diagnostic::new("E570", "stdlib", format!("สร้างคำขอ HTTP ไม่สำเร็จ: {}", e), "").with_span(None, sp))?;

        let resp = if is_https {
            let tls_cfg = rustls::ClientConfig::builder_with_provider(Arc::clone(&crypto_provider))
                .with_safe_default_protocol_versions()
                .map_err(|e| Diagnostic::new("E573", "stdlib", format!("ตั้งค่าเวอร์ชัน TLS ไม่สำเร็จ: {}", e), "").with_span(None, sp))?
                .with_platform_verifier()
                .map_err(|e| Diagnostic::new("E573", "stdlib", format!("ตั้งค่า TLS platform verifier ไม่สำเร็จ: {}", e), "").with_span(None, sp))?
                .with_no_client_auth();
            let connector = TlsConnector::from(Arc::new(tls_cfg));
            let sni = ServerName::try_from(host.clone())
                .map_err(|_| Diagnostic::new("E573", "stdlib", "ชื่อโฮสต์ TLS SNI ไม่ถูกต้อง", "").with_span(None, sp))?;
            let tls_stream = tokio::time::timeout(timeout, connector.connect(sni, tcp))
                .await
                .map_err(|_| Diagnostic::new("E574", "stdlib", "หมดเวลาการจับมือ TLS", "").with_span(None, sp))?
                .map_err(|e| Diagnostic::new("E573", "stdlib", format!("ตรวจสอบ TLS ล้มเหลว: {}", e), "").with_span(None, sp))?;
            let io = TokioIo::new(tls_stream);
            let (mut sender, conn) = hyper::client::conn::http1::handshake(io)
                .await
                .map_err(|e| Diagnostic::new("E576", "stdlib", format!("HTTP/1.1 handshake ล้มเหลว: {}", e), "").with_span(None, sp))?;
            tokio::spawn(async move {
                let _ = conn.await;
            });
            tokio::time::timeout(timeout, sender.send_request(hyper_req))
                .await
                .map_err(|_| Diagnostic::new("E574", "stdlib", "หมดเวลารอผลตอบกลับ HTTP", "").with_span(None, sp))?
                .map_err(|e| Diagnostic::new("E575", "stdlib", format!("ส่งคำขอ HTTP ไม่สำเร็จ: {}", e), "").with_span(None, sp))?
        } else {
            let io = TokioIo::new(tcp);
            let (mut sender, conn) = hyper::client::conn::http1::handshake(io)
                .await
                .map_err(|e| Diagnostic::new("E576", "stdlib", format!("HTTP/1.1 handshake ล้มเหลว: {}", e), "").with_span(None, sp))?;
            tokio::spawn(async move {
                let _ = conn.await;
            });
            tokio::time::timeout(timeout, sender.send_request(hyper_req))
                .await
                .map_err(|_| Diagnostic::new("E574", "stdlib", "หมดเวลารอผลตอบกลับ HTTP", "").with_span(None, sp))?
                .map_err(|e| Diagnostic::new("E575", "stdlib", format!("ส่งคำขอ HTTP ไม่สำเร็จ: {}", e), "").with_span(None, sp))?
        };

        let status = resp.status().as_u16();
        let headers: Vec<(String, String)> = resp
            .headers()
            .iter()
            .map(|(k, v)| (k.as_str().to_string(), v.to_str().unwrap_or("").to_string()))
            .collect();

        // Re-validate SSRF on every redirect hop (301/302/303/307/308)!
        if matches!(status, 301 | 302 | 303 | 307 | 308) {
            if let Some((_, loc)) = headers.iter().find(|(k, _)| k.eq_ignore_ascii_case("location")) {
                req.url = loc.clone();
                if status == 303 {
                    req.method = String::from("GET");
                    req.body = None;
                }
                continue;
            }
        }

        let collected = tokio::time::timeout(timeout, resp.into_body().collect())
            .await
            .map_err(|_| Diagnostic::new("E574", "stdlib", "หมดเวลาอ่านเนื้อหา HTTP", "").with_span(None, sp))?
            .map_err(|e| Diagnostic::new("E575", "stdlib", format!("อ่านเนื้อหา HTTP ไม่สำเร็จ: {}", e), "").with_span(None, sp))?
            .to_bytes();
        if collected.len() > MAX_RESPONSE_BYTES {
            return Err(Diagnostic::new("E577", "stdlib", "ขนาดเนื้อหาตอบกลับ HTTP เกิน 10 MB", "").with_span(None, sp));
        }

        return Ok(HttpResponseData {
            status,
            headers,
            body: collected.to_vec(),
        });
    }

    Err(Diagnostic::new("E576", "stdlib", "จำนวนการเปลี่ยนเส้นทาง (Redirect) เกินขีดจำกัดสูงสุด", "").with_span(None, sp))
}
