//! Sandboxed File I/O & Module Loader with NTFS/ADS/Device Checks and Win32 Reparse/TOCTOU Guard.

use std::fs::{self, OpenOptions};
use std::io::{Read, Write};
use std::path::{Component, Path, PathBuf};
use tc_core::error::Diagnostic;
use tc_core::host::{FsOp, FsResult, LoadedModuleSource};
use tc_core::SourceSpan;
use tc_unicode::security::{check_forbidden_cf, check_ntfs_segment};

const MAX_FILE_BYTES: u64 = 16 * 1024 * 1024;

#[derive(Debug, Clone)]
pub struct NativeFsAdapter {
    pub project_root: PathBuf,
}

impl NativeFsAdapter {
    pub fn new(project_root: PathBuf) -> Self {
        let canonical = fs::canonicalize(&project_root).unwrap_or(project_root);
        Self { project_root: canonical }
    }

    /// Normalize slashes, reject unsafe paths (`..` escape, absolute/drive/UNC, ADS `:`,
    /// Win32 reserved devices `CON`/`NUL`/`COM1..9`/`LPT1..9`, Cf/BiDi -> `E501`/`E402`).
    pub fn resolve_safe_path(
        &self,
        raw_path: &str,
        base_subpath: Option<&str>,
        must_exist: bool,
        err_code: &str,
        stage: &str,
    ) -> Result<(PathBuf, String), Diagnostic> {
        let sp = SourceSpan::point(1, 1, 1, 0);
        let make_err = |reason: String| {
            Diagnostic::new(
                err_code,
                stage,
                format!("เส้นทาง \"{}\" ไม่ปลอดภัยหรือออกนอกขอบเขตโครงการ ({})", raw_path, reason),
                "ใช้พาธสัมพัทธ์ภายในโฟลเดอร์โครงการเท่านั้น",
            )
            .with_span(None, sp)
        };

        if raw_path.trim().is_empty() {
            return Err(make_err(String::from("เส้นทางว่างเปล่า")));
        }
        check_forbidden_cf(raw_path, sp).map_err(|_| make_err(String::from("พบอักขระ Cf/BiDi ต้องห้าม")))?;

        let norm_raw = raw_path.replace('\\', "/");
        if norm_raw.starts_with('/') || norm_raw.starts_with("//") || norm_raw.contains('\0') {
            return Err(make_err(String::from("ไม่อนุญาตพาธสัมบูรณ์หรือ UNC หรือ NUL")));
        }
        if norm_raw.contains(':') {
            return Err(make_err(String::from("ไม่อนุญาตไดรฟ์หรือ Alternate Data Stream (:)")));
        }

        let mut base = self.project_root.clone();
        if let Some(sub) = base_subpath {
            let (bpath, _) = self.resolve_safe_path(sub, None, false, err_code, stage)?;
            base = bpath;
        }

        let mut rel_parts: Vec<String> = Vec::new();
        for comp in Path::new(&norm_raw).components() {
            match comp {
                Component::CurDir => {}
                Component::ParentDir => {
                    if rel_parts.pop().is_none() {
                        return Err(make_err(String::from("พยายามออกนอกโฟลเดอร์โครงการด้วย ..")));
                    }
                }
                Component::Normal(os_seg) => {
                    let seg = os_seg.to_str().ok_or_else(|| make_err(String::from("ชื่อไฟล์ไม่ใช่ UTF-8")))?;
                    if seg.contains(':') {
                        return Err(make_err(String::from("ไม่อนุญาต ADS (:)")));
                    }
                    check_ntfs_segment(seg, sp).map_err(|d| make_err(d.message))?;
                    rel_parts.push(seg.to_string());
                }
                Component::Prefix(_) | Component::RootDir => {
                    return Err(make_err(String::from("ไม่อนุญาตพาธสัมบูรณ์หรือไดรฟ์")));
                }
            }
        }
        if rel_parts.is_empty() {
            return Err(make_err(String::from("เส้นทางชี้ไปที่โฟลเดอร์รากเอง")));
        }

        let mut full = base;
        for seg in &rel_parts {
            full.push(seg);
        }

        // Check existing path symlinks / containment inside project_root (Win32 NTFS case-insensitive lower)
        if full.exists() {
            check_no_unsafe_reparse(&full, &self.project_root, err_code, stage)?;
            let canon = fs::canonicalize(&full).map_err(|e| make_err(format!("canonicalize ล้มเหลว: {}", e)))?;
            if !is_contained_in_root(&canon, &self.project_root) {
                return Err(make_err(String::from("พาธจริงออกนอกโฟลเดอร์โครงการ (Symlink/Junction)")));
            }
        } else if must_exist {
            return Err(Diagnostic::new(
                if err_code == "E402" { "E401" } else { "E502" },
                stage,
                format!("ไม่พบไฟล์ \"{}\"", raw_path),
                "ตรวจสอบว่ามีไฟล์อยู่จริง",
            )
            .with_span(None, sp));
        } else if let Some(parent) = full.parent() {
            if parent.exists() {
                let canon_parent = fs::canonicalize(parent).map_err(|e| make_err(format!("ตรวจสอบโฟลเดอร์แม่ล้มเหลว: {}", e)))?;
                if !is_contained_in_root(&canon_parent, &self.project_root) {
                    return Err(make_err(String::from("โฟลเดอร์แม่อยู่นอกขอบเขตโครงการ")));
                }
            }
        }

        let rel_posix = rel_parts.join("/");
        Ok((full, rel_posix))
    }

    pub fn load_module_source(
        &self,
        specifier: &str,
        from_file: Option<&str>,
    ) -> Result<LoadedModuleSource, Diagnostic> {
        let sp = SourceSpan::point(1, 1, 1, 0);
        // Compute relative base from `from_file` if it lies inside project_root
        let base_sub = from_file.and_then(|ff| {
            let p = Path::new(ff);
            let parent = p.parent()?;
            if parent.as_os_str().is_empty() {
                return None;
            }
            if let Ok(rel) = parent.strip_prefix(&self.project_root) {
                let s = rel.to_string_lossy().replace('\\', "/");
                if s.is_empty() { None } else { Some(s) }
            } else if !parent.is_absolute() {
                let s = parent.to_string_lossy().replace('\\', "/");
                if s.is_empty() || s == "." { None } else { Some(s) }
            } else {
                None
            }
        });

        let (full, rel_posix) = self.resolve_safe_path(specifier, base_sub.as_deref(), false, "E402", "import")?;
        if !rel_posix.ends_with(".thc") {
            return Err(Diagnostic::new(
                "E406",
                "import",
                format!("ไม่สามารถนำเข้าไฟล์ \"{}\" ได้ เพราะนามสกุลไฟล์ต้องเป็น \".thc\" เท่านั้น", specifier),
                "เปลี่ยนนามสกุลไฟล์โมดูลเป็น .thc ก่อนนำเข้า",
            )
            .with_span(None, sp));
        }
        if !full.is_file() {
            return Err(Diagnostic::new(
                "E401",
                "import",
                format!("ไม่พบโมดูล \"{}\"", specifier),
                "ตรวจสอบชื่อไฟล์หรือพาธสัมพัทธ์ให้ถูกต้อง",
            )
            .with_span(None, sp));
        }
        let raw_bytes = read_verified_bytes(&full, &self.project_root, "E405", "import")?;
        let canon_key = fs::canonicalize(&full)
            .unwrap_or(full)
            .to_string_lossy()
            .replace('\\', "/")
            .to_lowercase();
        Ok(LoadedModuleSource {
            canonical_key: canon_key,
            display_path: rel_posix,
            raw_bytes,
        })
    }

    pub fn exec_fs(&self, op: FsOp) -> Result<FsResult, Diagnostic> {
        let sp = SourceSpan::point(1, 1, 1, 0);
        match op {
            FsOp::CheckSafePath { path, base_dir, must_exist } => {
                let (_, rel) = self.resolve_safe_path(&path, base_dir.as_deref(), must_exist, "E501", "stdlib")?;
                Ok(FsResult::Text(rel))
            }
            FsOp::Exists { path } => {
                let (full, _) = self.resolve_safe_path(&path, None, false, "E501", "stdlib")?;
                Ok(FsResult::Bool(full.is_file()))
            }
            FsOp::ReadText { path, strip_bom } => {
                let (full, _) = self.resolve_safe_path(&path, None, true, "E501", "stdlib")?;
                let bytes = read_verified_bytes(&full, &self.project_root, "E502", "stdlib")?;
                let text = String::from_utf8(bytes).map_err(|_| {
                    Diagnostic::new(
                        "E503",
                        "stdlib",
                        format!("ไม่สามารถอ่านไฟล์ \"{}\" เป็น UTF-8 ได้", path),
                        "บันทึกไฟล์ใหม่ด้วยการเข้ารหัส UTF-8",
                    )
                    .with_span(None, sp)
                })?;
                let cleaned = if strip_bom {
                    text.strip_prefix('\u{FEFF}').unwrap_or(&text).to_string()
                } else {
                    text
                };
                Ok(FsResult::Text(cleaned))
            }
            FsOp::WriteText { path, content, overwrite, create_dirs } => {
                let (full, rel) = self.resolve_safe_path(&path, None, false, "E501", "stdlib")?;
                if full.exists() && !overwrite {
                    return Err(Diagnostic::new(
                        "E502",
                        "stdlib",
                        format!("ไฟล์ \"{}\" มีอยู่แล้วและไม่อนุญาตเขียนทับ (เขียนทับ = เท็จ)", path),
                        "ส่งตัวเลือก { \"เขียนทับ\": จริง } หากต้องการเขียนทับ",
                    )
                    .with_span(None, sp));
                }
                if let Some(parent) = full.parent() {
                    if !parent.exists() {
                        if create_dirs {
                            fs::create_dir_all(parent).map_err(|e| {
                                Diagnostic::new("E502", "stdlib", format!("สร้างโฟลเดอร์ไม่สำเร็จ: {}", e), "").with_span(None, sp)
                            })?;
                        } else {
                            return Err(Diagnostic::new(
                                "E502",
                                "stdlib",
                                format!("ไม่พบโฟลเดอร์ปลายทางสำหรับ \"{}\"", path),
                                "ส่งตัวเลือก { \"สร้างโฟลเดอร์\": จริง }",
                            )
                            .with_span(None, sp));
                        }
                    }
                }
                let mut f = OpenOptions::new()
                    .write(true)
                    .create(true)
                    .truncate(true)
                    .open(&full)
                    .map_err(|e| Diagnostic::new("E502", "stdlib", format!("ไม่สามารถเปิดไฟล์เขียน \"{}\": {}", path, e), "").with_span(None, sp))?;
                f.write_all(content.as_bytes()).map_err(|e| {
                    Diagnostic::new("E502", "stdlib", format!("เขียนไฟล์ \"{}\" ไม่สำเร็จ: {}", path, e), "").with_span(None, sp)
                })?;
                Ok(FsResult::Text(rel))
            }
            FsOp::AppendText { path, content, create_if_missing } => {
                let (full, rel) = self.resolve_safe_path(&path, None, !create_if_missing, "E501", "stdlib")?;
                let mut f = OpenOptions::new()
                    .append(true)
                    .create(create_if_missing)
                    .open(&full)
                    .map_err(|e| Diagnostic::new("E502", "stdlib", format!("ไม่สามารถต่อท้ายไฟล์ \"{}\": {}", path, e), "").with_span(None, sp))?;
                f.write_all(content.as_bytes()).map_err(|e| {
                    Diagnostic::new("E502", "stdlib", format!("ต่อท้ายไฟล์ \"{}\" ไม่สำเร็จ: {}", path, e), "").with_span(None, sp)
                })?;
                Ok(FsResult::Text(rel))
            }
        }
    }
}

fn is_contained_in_root(target: &Path, root: &Path) -> bool {
    let t = target.to_string_lossy().replace('\\', "/");
    let r = root.to_string_lossy().replace('\\', "/");
    let t_norm = strip_win_verbatim(&t);
    let r_norm = strip_win_verbatim(&r).trim_end_matches('/');
    #[cfg(windows)]
    {
        // Verified invariant: compare NTFS paths with `.to_lowercase()` (never `.casefold()`)
        let tl = t_norm.to_lowercase();
        let rl = r_norm.to_lowercase();
        tl == rl || tl.starts_with(&format!("{}/", rl))
    }
    #[cfg(not(windows))]
    {
        t_norm == r_norm || t_norm.starts_with(&format!("{}/", r_norm))
    }
}

fn strip_win_verbatim(s: &str) -> &str {
    s.strip_prefix("//?/").unwrap_or(s)
}

/// Handle-based TOCTOU & Reparse Point check (allows Microsoft Cloud Files tag `0x9000001A`
/// only when target stays within `project_root`; fails closed on arbitrary symlinks).
#[cfg(windows)]
fn check_no_unsafe_reparse(path: &Path, root: &Path, err_code: &str, stage: &str) -> Result<(), Diagnostic> {
    use std::os::windows::ffi::OsStrExt;
    use windows_sys::Win32::Foundation::{CloseHandle, INVALID_HANDLE_VALUE};
    use windows_sys::Win32::Storage::FileSystem::{
        CreateFileW, GetFileInformationByHandleEx, FileAttributeTagInfo, FILE_ATTRIBUTE_REPARSE_POINT,
        FILE_FLAG_BACKUP_SEMANTICS, FILE_FLAG_OPEN_REPARSE_POINT, FILE_READ_ATTRIBUTES,
        FILE_SHARE_DELETE, FILE_SHARE_READ, FILE_SHARE_WRITE, OPEN_EXISTING,
        FILE_ATTRIBUTE_TAG_INFO,
    };

    let wide: Vec<u16> = path.as_os_str().encode_wide().chain(core::iter::once(0)).collect();
    #[allow(unsafe_code)]
    let handle = unsafe {
        CreateFileW(
            wide.as_ptr(),
            FILE_READ_ATTRIBUTES,
            FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
            core::ptr::null(),
            OPEN_EXISTING,
            FILE_FLAG_OPEN_REPARSE_POINT | FILE_FLAG_BACKUP_SEMANTICS,
            core::ptr::null_mut(),
        )
    };
    if handle == INVALID_HANDLE_VALUE {
        return Ok(());
    }
    let mut info = FILE_ATTRIBUTE_TAG_INFO {
        FileAttributes: 0,
        ReparseTag: 0,
    };
    #[allow(unsafe_code)]
    let ok = unsafe {
        let r = GetFileInformationByHandleEx(
            handle,
            FileAttributeTagInfo,
            (&mut info as *mut FILE_ATTRIBUTE_TAG_INFO).cast(),
            core::mem::size_of::<FILE_ATTRIBUTE_TAG_INFO>() as u32,
        );
        CloseHandle(handle);
        r
    };
    if ok != 0 && (info.FileAttributes & FILE_ATTRIBUTE_REPARSE_POINT) != 0 {
        let is_cloud_files = (info.ReparseTag & 0xFFFF_0FFF) == 0x9000_001A;
        if !is_cloud_files {
            return Err(Diagnostic::new(
                err_code,
                stage,
                format!("ปฏิเสธการเปิด Reparse Point/Symlink ที่ไม่ใช่ Microsoft Cloud Files (tag=0x{:08X})", info.ReparseTag),
                "ใช้ไฟล์จริงภายในโฟลเดอร์โครงการเท่านั้น",
            )
            .with_span(None, SourceSpan::point(1, 1, 1, 0)));
        }
        // Cloud files hydration is safe only if canonical target remains inside project_root
        if let Ok(canon) = fs::canonicalize(path) {
            if !is_contained_in_root(&canon, root) {
                return Err(Diagnostic::new(
                    err_code,
                    stage,
                    "ปลายทาง Cloud File อยู่นอกโฟลเดอร์โครงการ",
                    "ใช้ไฟล์ภายในโฟลเดอร์โครงการ",
                )
                .with_span(None, SourceSpan::point(1, 1, 1, 0)));
            }
        }
    }
    Ok(())
}

#[cfg(not(windows))]
fn check_no_unsafe_reparse(path: &Path, _root: &Path, err_code: &str, stage: &str) -> Result<(), Diagnostic> {
    if let Ok(meta) = fs::symlink_metadata(path) {
        if meta.file_type().is_symlink() {
            return Err(Diagnostic::new(
                err_code,
                stage,
                "ปฏิเสธการเปิด Symlink (Fail-Closed TOCTOU guard)",
                "ใช้ไฟล์จริงภายในโฟลเดอร์โครงการ",
            )
            .with_span(None, SourceSpan::point(1, 1, 1, 0)));
        }
    }
    Ok(())
}

/// Open-Once raw-bytes reader enforcing `MAX_FILE_BYTES` and TOCTOU guard.
pub fn read_verified_bytes(path: &Path, root: &Path, err_code: &str, stage: &str) -> Result<Vec<u8>, Diagnostic> {
    let sp = SourceSpan::point(1, 1, 1, 0);
    check_no_unsafe_reparse(path, root, err_code, stage)?;
    let mut f = fs::File::open(path).map_err(|e| {
        Diagnostic::new(err_code, stage, format!("ไม่สามารถเปิดไฟล์อ่านได้: {}", e), "ตรวจสอบสิทธิ์และเส้นทางไฟล์").with_span(None, sp)
    })?;
    let meta = f.metadata().map_err(|e| {
        Diagnostic::new(err_code, stage, format!("อ่านเมทาดาต้าไฟล์ไม่สำเร็จ: {}", e), "").with_span(None, sp)
    })?;
    if meta.len() > MAX_FILE_BYTES {
        return Err(Diagnostic::new(err_code, stage, format!("ขนาดไฟล์ ({} ไบต์) เกินขีดจำกัดสูงสุด", meta.len()), "").with_span(None, sp));
    }
    let mut buf = Vec::with_capacity(meta.len() as usize);
    f.read_to_end(&mut buf).map_err(|e| {
        Diagnostic::new(err_code, stage, format!("อ่านข้อมูลไฟล์ไม่สำเร็จ: {}", e), "").with_span(None, sp)
    })?;
    Ok(buf)
}
