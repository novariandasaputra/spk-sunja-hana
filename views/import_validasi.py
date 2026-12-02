"""
views/import_validasi.py — Halaman Import & Validasi Data (Pastel Blue Minimalist)
"""
import io
import re
import streamlit as st
import pandas as pd
from database import get_connection, get_all_categories
from ui_helpers import render_page_header, section_title

REQUIRED_COLS = {"Kode", "Kategori", "Bulan", "Tahun", "Qty", "Amount"}
MONTH_MAP = {
    "januari": 1, "jan": 1, "january": 1,
    "februari": 2, "feb": 2, "february": 2,
    "maret": 3, "mar": 3, "march": 3,
    "april": 4, "apr": 4,
    "mei": 5, "may": 5,
    "juni": 6, "jun": 6, "june": 6,
    "juli": 7, "jul": 7, "july": 7,
    "agustus": 8, "agu": 8, "ags": 8, "aug": 8, "august": 8,
    "september": 9, "sep": 9, "sept": 9,
    "oktober": 10, "okt": 10, "oct": 10, "october": 10,
    "november": 11, "nov": 11,
    "desember": 12, "des": 12, "dec": 12, "december": 12,
}


def _normalize_columns(df: pd.DataFrame) -> pd.DataFrame:
    """Normalize column names case-insensitively to expected canonical names."""
    canonical = {c.lower(): c for c in REQUIRED_COLS}
    rename_map = {}
    for col in df.columns:
        key = str(col).strip().lower()
        if key in canonical:
            rename_map[col] = canonical[key]
    return df.rename(columns=rename_map)


def _norm_kode(val) -> str:
    if pd.isna(val):
        return ""
    s = str(val).strip()
    if re.fullmatch(r"\d+\.0+", s):
        s = s.split(".")[0]
    return s


def _parse_bulan(val):
    if pd.isna(val):
        return None
    s = str(val).strip().lower()
    if s in MONTH_MAP:
        return MONTH_MAP[s]
    try:
        num = int(float(s))
        return num if 1 <= num <= 12 else None
    except (ValueError, TypeError):
        return None


def _parse_number(val, default=0.0):
    if pd.isna(val):
        return default
    if isinstance(val, (int, float)):
        return float(val)
    s = str(val).strip()
    s = re.sub(r"^(rp\.?\s*)", "", s, flags=re.IGNORECASE)
    s = s.replace(" ", "")
    if not s:
        return default
    # Handle Indonesian thousand-dot formatting like "1.200.000" vs "1,200,000"
    if "," in s and "." in s:
        if s.rfind(",") > s.rfind("."):
            s = s.replace(".", "").replace(",", ".")
        else:
            s = s.replace(",", "")
    elif "," in s:
        parts = s.split(",")
        if all(len(p) == 3 for p in parts[1:]):
            s = s.replace(",", "")
        else:
            s = s.replace(",", ".")
    elif "." in s:
        parts = s.split(".")
        if len(parts) > 2 or (len(parts) == 2 and len(parts[1]) == 3):
            s = s.replace(".", "")
    try:
        return float(s)
    except ValueError:
        return None


def _validate(df: pd.DataFrame, categories: list, auto_create: bool = True) -> dict:
    by_name = {c["nama"].strip().lower(): c for c in categories}
    by_kode = {}
    for c in categories:
        k = str(c["kode"]).strip()
        by_kode[k] = c
        if k.isdigit():
            by_kode[str(int(k))] = c

    valid_rows = []
    duplicate_rows = []
    invalid_rows = []
    new_categories = []
    new_cat_names = set()
    seen = set()

    for _, row in df.iterrows():
        raw = row.to_dict()
        kode = _norm_kode(row.get("Kode", ""))
        nama = "" if pd.isna(row.get("Kategori", "")) else str(row.get("Kategori", "")).strip()

        # Match category by name when Kategori is provided; only fallback to Kode when Kategori is empty.
        matched_cat = by_name.get(nama.lower()) if nama else (by_kode.get(kode) or by_kode.get(kode.zfill(3)))

        if matched_cat is None:
            if not nama or not auto_create:
                reason = "Kategori tidak ditemukan" if nama else "Nama kategori kosong"
                invalid_rows.append({**raw, "Keterangan": reason})
                continue
            cat_key = f"new:{nama.lower()}"
            if nama.lower() not in new_cat_names:
                new_cat_names.add(nama.lower())
                new_categories.append({"kode": kode, "nama": nama})
        else:
            cat_key = f"id:{matched_cat['id']}"

        bulan_num = _parse_bulan(row.get("Bulan", ""))
        if bulan_num is None:
            invalid_rows.append({**raw, "Keterangan": "Bulan tidak valid"})
            continue

        tahun_val = _parse_number(row.get("Tahun", None), default=None)
        if tahun_val is None or not (2000 <= int(tahun_val) <= 2100):
            invalid_rows.append({**raw, "Keterangan": "Tahun tidak valid"})
            continue
        tahun = int(tahun_val)

        qty_val = _parse_number(row.get("Qty", 0), default=0.0)
        amount_val = _parse_number(row.get("Amount", 0), default=0.0)
        if qty_val is None or amount_val is None:
            invalid_rows.append({**raw, "Keterangan": "Qty/Amount bukan angka"})
            continue

        key = (cat_key, tahun, bulan_num)
        if key in seen:
            duplicate_rows.append({**raw, "Keterangan": "Duplikat periode & kategori"})
        else:
            seen.add(key)
            valid_rows.append({
                **raw,
                "_matched_cat_id": matched_cat["id"] if matched_cat else None,
                "_kode": kode,
                "_nama": matched_cat["nama"] if matched_cat else nama,
                "_bulan_num": bulan_num,
                "_tahun": tahun,
                "_qty": int(round(qty_val)),
                "_amount": float(amount_val),
            })

    return {
        "valid": valid_rows,
        "duplicates": duplicate_rows,
        "not_found": invalid_rows,
        "new_categories": new_categories,
        "total": len(df),
    }


def _next_available_kode(used_kodes: set, preferred: str = "") -> str:
    if preferred:
        cand = preferred.zfill(3) if preferred.isdigit() else preferred
        if cand not in used_kodes:
            used_kodes.add(cand)
            return cand
    numeric_vals = [int(k) for k in used_kodes if str(k).isdigit()]
    nxt = (max(numeric_vals) + 1) if numeric_vals else 1
    while str(nxt).zfill(3) in used_kodes:
        nxt += 1
    code = str(nxt).zfill(3)
    used_kodes.add(code)
    return code


def _do_import(valid_rows: list, categories: list):
    conn = get_connection()
    cur = conn.cursor()

    cur.execute("SELECT id, kode, nama FROM categories")
    existing = [dict(r) for r in cur.fetchall()]
    by_name = {c["nama"].strip().lower(): c["id"] for c in existing}
    used_kodes = {str(c["kode"]).strip() for c in existing}

    imported = 0
    created_cats = 0
    for row in valid_rows:
        cat_id = row.get("_matched_cat_id")
        if cat_id is None:
            nama = row["_nama"].strip()
            cat_id = by_name.get(nama.lower())
            if cat_id is None:
                kode = _next_available_kode(used_kodes, row.get("_kode", ""))
                cur.execute(
                    "INSERT INTO categories (kode, nama, status) VALUES (?, ?, 'Aktif')",
                    (kode, nama),
                )
                cat_id = cur.lastrowid
                by_name[nama.lower()] = cat_id
                created_cats += 1

        cur.execute("""
            INSERT INTO monthly_sales (category_id, tahun, bulan, qty, amount)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(category_id, tahun, bulan)
            DO UPDATE SET qty=excluded.qty, amount=excluded.amount
        """, (cat_id, int(row["_tahun"]), int(row["_bulan_num"]), int(row["_qty"]), float(row["_amount"])))
        imported += 1

    conn.commit()
    conn.close()
    return imported, created_cats


def _make_template() -> bytes:
    sample = pd.DataFrame({
        "Kode":     ["001", "002", "003"],
        "Kategori": ["Rokok", "Alat Tulis", "Minuman Instan"],
        "Bulan":    ["November", "November", "November"],
        "Tahun":    [2026, 2026, 2026],
        "Qty":      [120, 85, 75],
        "Amount":   [1200000, 850000, 750000],
    })
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        sample.to_excel(writer, index=False, sheet_name="Data Penjualan")
    return buf.getvalue()


def _step_bar(active: int):
    steps = ["1. Upload File", "2. Pratinjau", "3. Validasi", "4. Konfirmasi"]
    cols = st.columns(len(steps), gap="small")
    for i, (col, label) in enumerate(zip(cols, steps), start=1):
        with col:
            if i < active:
                color, bg, border = "#2D6A4F", "#E6F6EE", "#B7E4C7"
            elif i == active:
                color, bg, border = "#1E4976", "#E6F0FA", "#B6D4F2"
            else:
                color, bg, border = "#829AB1", "#FFFFFF", "#E2ECF5"
            weight = "600" if i <= active else "500"
            st.markdown(
                f'<div style="text-align:center;padding:0.55rem 0.5rem;border-radius:8px;'
                f'background:{bg};color:{color};border:1px solid {border};'
                f'font-weight:{weight};font-size:0.82rem;">{label}</div>',
                unsafe_allow_html=True,
            )


def show():
    render_page_header("Import & Validasi Data", "Unggah dan validasi data penjualan dari file Excel", icon_key="upload", tone="blue")

    for key, default in [
        ("iv_step", 1),
        ("iv_df", None),
        ("iv_validation", None),
        ("iv_imported", False),
        ("iv_import_stats", None),
    ]:
        if key not in st.session_state:
            st.session_state[key] = default

    step = st.session_state.iv_step
    _step_bar(step)
    st.markdown("<div style='margin-top:1.1rem;'></div>", unsafe_allow_html=True)

    categories = get_all_categories()

    # ── STEP 1: Upload File ───────────────────────────────────────────────────
    if step == 1:
        col_main, col_tip = st.columns([3, 2], gap="large")

        with col_main:
            with st.container(border=True):
                section_title("Upload File Excel", icon_key="upload", tone="blue")

                uploaded = st.file_uploader(
                    "Pilih file .xlsx atau .xls",
                    type=["xlsx", "xls"],
                    help="Format kolom: Kode | Kategori | Bulan | Tahun | Qty | Amount",
                    label_visibility="collapsed",
                )

                st.markdown(
                    '<p style="color:#64748B;font-size:0.78rem;margin-top:0.4rem;margin-bottom:0;">'
                    'Drag & drop file Excel di sini atau klik Browse files. Format yang didukung: .xlsx, .xls</p>',
                    unsafe_allow_html=True,
                )

            if uploaded:
                try:
                    df = _normalize_columns(pd.read_excel(uploaded))
                    st.session_state.iv_df = df
                    missing = REQUIRED_COLS - set(df.columns)
                    if missing:
                        st.error(f"Kolom wajib tidak ditemukan: {', '.join(sorted(missing))}")
                    else:
                        st.success(f"File berhasil dibaca: {len(df)} baris data terdeteksi.")
                        if st.button("Lanjutkan ke Pratinjau", type="primary", use_container_width=True):
                            st.session_state.iv_step = 2
                            st.rerun()
                except Exception as e:
                    st.error(f"Gagal membaca file: {e}")

        with col_tip:
            st.markdown(
                '<div style="background:#E6F0FA;border:1px solid #C8DDF3;border-radius:12px;'
                'padding:1.25rem 1.4rem;font-size:0.83rem;color:#243B53;">'
                '<div style="font-weight:600;color:#1E4976;margin-bottom:0.5rem;">Panduan Format File</div>'
                '<ul style="margin:0;padding-left:1.2rem;line-height:1.9;color:#486581;">'
                '<li><b>Kode</b>: Kode kategori (mis. 001 atau 1)</li>'
                '<li><b>Kategori</b>: Nama kategori (kategori baru akan otomatis didaftarkan)</li>'
                '<li><b>Bulan</b>: Nama bulan (mis. November) atau angka 1–12</li>'
                '<li><b>Tahun</b>: Tahun (mis. 2026)</li>'
                '<li><b>Qty</b>: Jumlah penjualan</li>'
                '<li><b>Amount</b>: Total nilai (angka)</li>'
                '</ul></div>',
                unsafe_allow_html=True,
            )
            st.markdown("<div style='margin-top:0.75rem;'></div>", unsafe_allow_html=True)
            tmpl = _make_template()
            st.download_button(
                "Unduh Template Excel",
                data=tmpl,
                file_name="template_import_spk.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                use_container_width=True,
            )

    # ── STEP 2: Pratinjau ─────────────────────────────────────────────────────
    elif step == 2:
        df = st.session_state.iv_df
        if df is None:
            st.session_state.iv_step = 1
            st.rerun()

        with st.container(border=True):
            section_title("Pratinjau Data (10 baris pertama)", icon_key="file", tone="blue")
            st.dataframe(df.head(10), use_container_width=True, hide_index=True)
            st.markdown(
                f"<p style='color:#627D98;font-size:0.8rem;margin:0.5rem 0 0;'>Total: {len(df)} baris</p>",
                unsafe_allow_html=True,
            )

        st.markdown("<div style='margin-top:1rem;'></div>", unsafe_allow_html=True)
        col1, col2 = st.columns(2)
        with col1:
            if st.button("Kembali", use_container_width=True):
                st.session_state.iv_step = 1
                st.rerun()
        with col2:
            if st.button("Validasi Data", type="primary", use_container_width=True):
                result = _validate(df, categories, auto_create=True)
                st.session_state.iv_validation = result
                st.session_state.iv_step = 3
                st.rerun()

    # ── STEP 3: Validasi ──────────────────────────────────────────────────────
    elif step == 3:
        df = st.session_state.iv_df
        result = st.session_state.iv_validation
        if df is None or result is None:
            st.session_state.iv_step = 1
            st.rerun()

        auto_create = st.checkbox(
            "Otomatis daftarkan kategori baru yang belum ada di database",
            value=True,
            key="iv_auto_create",
        )
        result = _validate(df, categories, auto_create=auto_create)
        st.session_state.iv_validation = result

        col_res, col_prev = st.columns(2, gap="large")

        with col_res:
            with st.container(border=True):
                section_title("Hasil Validasi", icon_key="chart", tone="blue")

                items = [
                    ("Data valid",           len(result["valid"]),          "#2D6A4F", "#E6F6EE"),
                    ("Kategori baru",        len(result["new_categories"]), "#1E4976", "#E6F0FA"),
                    ("Duplikat",             len(result["duplicates"]),     "#9C5A2B", "#FDF1E7"),
                    ("Data bermasalah",      len(result["not_found"]),      "#9B3B39", "#FBECEC"),
                ]
                for label, count, color, bg in items:
                    unit = "kategori" if label == "Kategori baru" else "baris"
                    st.markdown(
                        f'<div style="display:flex;align-items:center;justify-content:space-between;'
                        f'padding:0.65rem 0.9rem;border-radius:8px;background:{bg};'
                        f'margin-bottom:0.5rem;">'
                        f'<span style="font-size:0.85rem;color:{color};font-weight:500;">{label}</span>'
                        f'<span style="font-weight:700;color:{color};font-size:0.95rem;">{count} {unit}</span>'
                        f'</div>',
                        unsafe_allow_html=True,
                    )

        with col_prev:
            if result["not_found"] or result["duplicates"]:
                with st.container(border=True):
                    section_title("Data Bermasalah", icon_key="info", tone="rose")
                    problem_df = pd.DataFrame(result["not_found"] + result["duplicates"])
                    disp_cols = [c for c in ["Kode", "Kategori", "Bulan", "Tahun", "Keterangan"] if c in problem_df.columns]
                    st.dataframe(problem_df[disp_cols].head(10), hide_index=True, use_container_width=True)
            elif result["new_categories"]:
                with st.container(border=True):
                    section_title("Kategori Baru Akan Didaftarkan", icon_key="folder", tone="mint")
                    new_df = pd.DataFrame(result["new_categories"]).rename(columns={"kode": "Kode Excel", "nama": "Nama Kategori"})
                    st.dataframe(new_df, hide_index=True, use_container_width=True)
            else:
                st.markdown(
                    '<div style="background:#E6F6EE;border:1px solid #B7E4C7;border-radius:12px;'
                    'padding:2.25rem;text-align:center;">'
                    '<div style="font-weight:600;color:#2D6A4F;font-size:1rem;">Semua data valid</div>'
                    '<div style="color:#40916C;font-size:0.82rem;margin-top:0.25rem;">'
                    'Data siap untuk diimport ke database.</div></div>',
                    unsafe_allow_html=True,
                )

        st.markdown("<div style='margin-top:1rem;'></div>", unsafe_allow_html=True)
        col1, col2 = st.columns(2)
        with col1:
            if st.button("Kembali ke Pratinjau", use_container_width=True):
                st.session_state.iv_step = 2
                st.rerun()
        with col2:
            disabled = len(result["valid"]) == 0
            lbl = f"Lanjutkan ke Import ({len(result['valid'])} baris valid)"
            if st.button(lbl, type="primary", use_container_width=True, disabled=disabled):
                st.session_state.iv_step = 4
                st.rerun()

    # ── STEP 4: Konfirmasi & Import ───────────────────────────────────────────
    elif step == 4:
        result = st.session_state.iv_validation
        if result is None:
            st.session_state.iv_step = 1
            st.rerun()

        with st.container(border=True):
            section_title("Konfirmasi Import Data", icon_key="upload", tone="blue")

            col_a, col_b, col_c = st.columns(3)
            with col_a:
                st.markdown(
                    f'<div style="text-align:center;padding:1rem;background:#E6F6EE;border-radius:10px;">'
                    f'<div style="font-size:1.8rem;font-weight:700;color:#2D6A4F;">{len(result["valid"])}</div>'
                    f'<div style="color:#2D6A4F;font-size:0.82rem;">Baris akan diimport</div></div>',
                    unsafe_allow_html=True,
                )
            with col_b:
                st.markdown(
                    f'<div style="text-align:center;padding:1rem;background:#E6F0FA;border-radius:10px;">'
                    f'<div style="font-size:1.8rem;font-weight:700;color:#1E4976;">{len(result.get("new_categories", []))}</div>'
                    f'<div style="color:#1E4976;font-size:0.82rem;">Kategori baru dibuat</div></div>',
                    unsafe_allow_html=True,
                )
            with col_c:
                ignored = len(result["duplicates"]) + len(result["not_found"])
                st.markdown(
                    f'<div style="text-align:center;padding:1rem;background:#FDF1E7;border-radius:10px;">'
                    f'<div style="font-size:1.8rem;font-weight:700;color:#9C5A2B;">{ignored}</div>'
                    f'<div style="color:#9C5A2B;font-size:0.82rem;">Baris diabaikan</div></div>',
                    unsafe_allow_html=True,
                )

            st.markdown(
                '<p style="color:#627D98;font-size:0.82rem;margin-top:0.85rem;margin-bottom:0;text-align:center;">'
                'Data pada kategori dan periode yang sama akan diperbarui secara otomatis.</p>',
                unsafe_allow_html=True,
            )

        st.markdown("<div style='margin-top:1rem;'></div>", unsafe_allow_html=True)

        if st.session_state.iv_imported:
            stats = st.session_state.get("iv_import_stats") or {}
            imp_cnt = stats.get("imported", len(result["valid"]))
            new_cnt = stats.get("created_cats", 0)
            msg = f"Import selesai: **{imp_cnt} baris** data penjualan berhasil disimpan ke database"
            if new_cnt:
                msg += f" dan **{new_cnt} kategori baru** berhasil ditambahkan"
            st.success(msg + ".")

            b1, b2, b3 = st.columns(3)
            with b1:
                if st.button("Import Data Baru", use_container_width=True):
                    st.session_state.iv_step = 1
                    st.session_state.iv_df = None
                    st.session_state.iv_validation = None
                    st.session_state.iv_imported = False
                    st.session_state.iv_import_stats = None
                    st.rerun()
            with b2:
                if st.button("Lihat Data Penjualan", use_container_width=True):
                    st.session_state.current_page = "Data Penjualan"
                    st.rerun()
            with b3:
                if st.button("Jalankan Analisis CRITIC-TOPSIS", type="primary", use_container_width=True):
                    st.session_state.current_page = "Analisis CRITIC-TOPSIS"
                    st.rerun()
        else:
            col1, col2 = st.columns(2)
            with col1:
                if st.button("Kembali", use_container_width=True):
                    st.session_state.iv_step = 3
                    st.rerun()
            with col2:
                if st.button("Konfirmasi & Import", type="primary", use_container_width=True):
                    with st.spinner("Mengimport data..."):
                        imp_cnt, new_cnt = _do_import(result["valid"], categories)
                    st.session_state.iv_imported = True
                    st.session_state.iv_import_stats = {
                        "imported": imp_cnt,
                        "created_cats": new_cnt,
                    }
                    st.rerun()
