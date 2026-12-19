"""
Zero-dependency pure-Python PDF 1.4 generator for crisp, searchable attendance reports.
Produces valid PDF documents using built-in Helvetica / Helvetica-Bold fonts.
"""
import datetime


def _pdf_escape(text: str) -> str:
    """Escapes text safely for PDF literal string objects using Latin-1 compatible chars."""
    s = str(text if text is not None else "")
    s = s.encode("latin-1", errors="replace").decode("latin-1")
    return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _truncate(text: str, max_chars: int) -> str:
    s = str(text if text is not None else "")
    if len(s) <= max_chars:
        return s
    return s[: max(1, max_chars - 1)] + "."


def build_attendance_pdf(
    title: str,
    subtitle: str,
    summary_items: list,
    headers: list,
    rows: list,
    col_widths: list = None,
) -> bytes:
    """
    Generates a clean, multi-page A4 landscape/portrait PDF byte string.
    Uses landscape A4 (842 x 595 pt) when there are > 6 columns.
    """
    is_landscape = len(headers) > 6
    page_w, page_h = (842.0, 595.0) if is_landscape else (595.0, 842.0)
    margin_x = 36.0
    usable_w = page_w - (margin_x * 2)

    if not col_widths or len(col_widths) != len(headers):
        col_widths = [usable_w / max(len(headers), 1)] * len(headers)
    else:
        scale = usable_w / sum(col_widths)
        col_widths = [w * scale for w in col_widths]

    row_h = 20.0
    header_h = 24.0
    bottom_limit = 48.0
    generated_at = datetime.datetime.now().strftime("%Y-%m-%d %I:%M:%S %p")

    pages_streams = []

    def new_page_cmds(page_num: int):
        cmds = []
        # Top dark accent bar
        cmds.append(f"0.118 0.161 0.231 rg 0 {page_h - 68:.1f} {page_w:.1f} 68 re f")
        cmds.append("0.388 0.400 0.945 rg 0 " + f"{page_h - 72:.1f} {page_w:.1f} 4 re f")
        # Title & Subtitle
        cmds.append(f"1 1 1 rg BT /F2 17 Tf {margin_x:.1f} {page_h - 34:.1f} Td ({_pdf_escape(title)}) Tj ET")
        cmds.append(f"0.796 0.835 0.882 rg BT /F1 9.5 Tf {margin_x:.1f} {page_h - 52:.1f} Td ({_pdf_escape(subtitle)}) Tj ET")
        cmds.append(f"0.580 0.639 0.722 rg BT /F1 8.5 Tf {page_w - margin_x - 190:.1f} {page_h - 34:.1f} Td (Generated: {_pdf_escape(generated_at)}) Tj ET")

        y = page_h - 94.0

        # Summary pills on first page
        if page_num == 1 and summary_items:
            gap = 10.0
            n = len(summary_items)
            box_w = (usable_w - gap * (n - 1)) / n
            for i, (label, val) in enumerate(summary_items):
                bx = margin_x + i * (box_w + gap)
                cmds.append(f"0.945 0.961 0.976 rg {bx:.1f} {y - 34:.1f} {box_w:.1f} 38 re f")
                cmds.append(f"0.800 0.835 0.882 RG 0.6 w {bx:.1f} {y - 34:.1f} {box_w:.1f} 38 re S")
                cmds.append(f"0.392 0.455 0.545 rg BT /F1 8 Tf {bx + 10:.1f} {y - 10:.1f} Td ({_pdf_escape(label)}) Tj ET")
                cmds.append(f"0.059 0.090 0.165 rg BT /F2 13 Tf {bx + 10:.1f} {y - 26:.1f} Td ({_pdf_escape(val)}) Tj ET")
            y -= 54.0

        # Table header row
        cmds.append(f"0.200 0.255 0.333 rg {margin_x:.1f} {y - header_h:.1f} {usable_w:.1f} {header_h:.1f} re f")
        cx = margin_x
        for h_text, cw in zip(headers, col_widths):
            max_ch = max(4, int((cw - 10) / 4.8))
            cmds.append(f"1 1 1 rg BT /F2 8.5 Tf {cx + 6:.1f} {y - 15.5:.1f} Td ({_pdf_escape(_truncate(h_text, max_ch))}) Tj ET")
            cx += cw
        y -= header_h
        return cmds, y

    page_num = 1
    cmds, y = new_page_cmds(page_num)

    if not rows:
        cmds.append(f"0.392 0.455 0.545 rg BT /F1 10 Tf {margin_x + 8:.1f} {y - 22:.1f} Td (No records found for the selected criteria.) Tj ET")
    else:
        for idx, row in enumerate(rows):
            if y - row_h < bottom_limit:
                pages_streams.append("\n".join(cmds))
                page_num += 1
                cmds, y = new_page_cmds(page_num)

            if idx % 2 == 1:
                cmds.append(f"0.973 0.980 0.988 rg {margin_x:.1f} {y - row_h:.1f} {usable_w:.1f} {row_h:.1f} re f")
            cmds.append(f"0.886 0.910 0.941 RG 0.4 w {margin_x:.1f} {y - row_h:.1f} m {margin_x + usable_w:.1f} {y - row_h:.1f} l S")

            cx = margin_x
            for val, cw in zip(row, col_widths):
                max_ch = max(4, int((cw - 10) / 4.4))
                cmds.append(f"0.118 0.161 0.231 rg BT /F1 8.2 Tf {cx + 6:.1f} {y - 13.5:.1f} Td ({_pdf_escape(_truncate(val, max_ch))}) Tj ET")
                cx += cw
            y -= row_h

    pages_streams.append("\n".join(cmds))

    total_pages = len(pages_streams)
    # Add footer to each page
    final_streams = []
    for p_idx, stream_str in enumerate(pages_streams, start=1):
        footer = (
            f"\n0.886 0.910 0.941 RG 0.5 w {margin_x:.1f} 32 m {page_w - margin_x:.1f} 32 l S"
            f"\n0.580 0.639 0.722 rg BT /F1 8 Tf {margin_x:.1f} 19 Td (Attendance Studio 2.0 - Official Compliance Report) Tj ET"
            f"\n0.580 0.639 0.722 rg BT /F1 8 Tf {page_w - margin_x - 70:.1f} 19 Td (Page {p_idx} of {total_pages}) Tj ET"
        )
        final_streams.append((stream_str + footer).encode("latin-1"))

    # Build PDF objects
    objects = []  # index i -> bytes of object (i+1)
    # 1: Catalog, 2: Pages, 3: Font F1 (Helvetica), 4: Font F2 (Helvetica-Bold)
    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objects.append(b"")  # placeholder for Pages
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>")

    page_obj_ids = []
    for stream_bytes in final_streams:
        content_id = len(objects) + 1
        objects.append(
            f"<< /Length {len(stream_bytes)} >>\nstream\n".encode("ascii")
            + stream_bytes
            + b"\nendstream"
        )
        page_id = len(objects) + 1
        page_obj_ids.append(page_id)
        page_dict = (
            f"<< /Type /Page /Parent 2 0 R "
            f"/MediaBox [0 0 {page_w:.0f} {page_h:.0f}] "
            f"/Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> "
            f"/Contents {content_id} 0 R >>"
        ).encode("ascii")
        objects.append(page_dict)

    kids = " ".join(f"{pid} 0 R" for pid in page_obj_ids)
    objects[1] = f"<< /Type /Pages /Kids [{kids}] /Count {len(page_obj_ids)} >>".encode("ascii")

    # Serialize with exact xref offsets
    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = [0]
    for obj_num, obj_body in enumerate(objects, start=1):
        offsets.append(len(out))
        out.extend(f"{obj_num} 0 obj\n".encode("ascii"))
        out.extend(obj_body)
        out.extend(b"\nendobj\n")

    xref_pos = len(out)
    out.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    out.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("ascii"))

    out.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii")
    )
    return bytes(out)
