//! Custom UTF-8 Byte `Content-Length: N\r\n\r\n` Framing for DAP over `stdio`.

use std::io::{BufRead, Write};
use serde_json::Value as JsonValue;

const MAX_DAP_MESSAGE_BYTES: usize = 8 * 1024 * 1024;

pub fn read_dap_message<R: BufRead>(reader: &mut R) -> Result<Option<JsonValue>, String> {
    let mut content_length: Option<usize> = None;
    let mut header_line = String::new();
    loop {
        header_line.clear();
        let n = reader.read_line(&mut header_line).map_err(|e| e.to_string())?;
        if n == 0 {
            return Ok(None); // EOF
        }
        let trimmed = header_line.trim_end_matches(['\r', '\n']);
        if trimmed.is_empty() {
            if content_length.is_some() {
                break;
            }
            continue;
        }
        if let Some((k, v)) = trimmed.split_once(':') {
            if k.trim().eq_ignore_ascii_case("content-length") {
                content_length = v.trim().parse::<usize>().ok();
            }
        }
    }
    let Some(len) = content_length else {
        return Err(String::from("DAP header missing Content-Length"));
    };
    if len > MAX_DAP_MESSAGE_BYTES {
        return Err(format!("DAP frame too large: {} bytes", len));
    }
    let mut buf = vec![0u8; len];
    reader.read_exact(&mut buf).map_err(|e| e.to_string())?;
    let val: JsonValue = serde_json::from_slice(&buf).map_err(|e| e.to_string())?;
    Ok(Some(val))
}

pub fn write_dap_message<W: Write>(writer: &mut W, msg: &JsonValue) -> Result<(), String> {
    let body = serde_json::to_vec(msg).map_err(|e| e.to_string())?;
    let header = format!("Content-Length: {}\r\n\r\n", body.len());
    writer.write_all(header.as_bytes()).map_err(|e| e.to_string())?;
    writer.write_all(&body).map_err(|e| e.to_string())?;
    writer.flush().map_err(|e| e.to_string())?;
    Ok(())
}
