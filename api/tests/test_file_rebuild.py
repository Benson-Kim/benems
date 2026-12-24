"""Hostile and ordinary files through identification and the separate rebuild process."""

from __future__ import annotations

import io
import json
import struct
import subprocess
import sys
from pathlib import Path
from typing import Any

import pikepdf
import pytest
from PIL import Image

from apps.documents.domain.filenames import clean_stem, download_name
from apps.documents.domain.kinds import FileKind, FileRefusedError, Refusal, identify
from apps.documents.rebuild import child, runner
from apps.documents.rebuild.pictures import without_jpeg2000_details, without_jpeg_details
from apps.documents.rebuild.runner import RebuildFailedError, rebuild
from tests import file_samples as samples


def cleaned(data: bytes, folder: Path) -> bytes:
    source, target = folder / "source", folder / "target"
    source.write_bytes(data)
    rebuild(source, target, identify(io.BytesIO(data)))
    return target.read_bytes()


def refusal_of(data: bytes, folder: Path) -> Refusal:
    with pytest.raises(FileRefusedError) as raised:
        cleaned(data, folder)
    return raised.value.refusal


def everything_in(data: bytes) -> bytes:
    """The PDF rewritten without compression, so its text can be searched."""
    out = io.BytesIO()
    with pikepdf.open(io.BytesIO(data)) as pdf:
        pdf.save(
            out,
            compress_streams=False,
            stream_decode_level=pikepdf.StreamDecodeLevel.generalized,
            object_stream_mode=pikepdf.ObjectStreamMode.disable,
        )
    return out.getvalue()


@pytest.mark.parametrize(
    "data",
    [
        b"<svg xmlns='http://www.w3.org/2000/svg'><script>1</script></svg>",
        b"<!doctype html><script>1</script>",
        b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 600,
        samples.archive("word/vbaProject.bin"),
        b"MZ\x90\x00",
        b"GIF89a",
        b"",
        b" %PDF-1.7",
    ],
    ids=["svg", "html", "old-office", "office-archive", "program", "gif", "empty", "shifted-pdf"],
)
def test_other_types_are_refused(data: bytes) -> None:
    with pytest.raises(FileRefusedError) as raised:
        identify(io.BytesIO(data))
    assert raised.value.refusal is Refusal.UNSUPPORTED_TYPE


@pytest.mark.parametrize(
    "data",
    [
        samples.image("JPEG") + samples.archive(),
        samples.image("PNG") + samples.archive("payload.class"),
        samples.plain_pdf() + samples.archive(),
        samples.image("JPEG") + b"<html><script>1</script></html>",
        samples.image("JPEG", comment=b"%PDF-1.7 1 0 obj"),
        samples.image("JPEG", comment=b"<script>1</script>"),
        samples.plain_pdf() + b"\n<script>1</script>",
        samples.plain_pdf() + b"\n<script>1</script>" + b" " * 9000,
        samples.plain_pdf().replace(b"%PDF-", b"%PDF-1.7\n<html><script>1</script>\n%PDF-", 1),
    ],
    ids=[
        "jpeg-zip",
        "png-jar",
        "pdf-zip",
        "jpeg-html",
        "jpeg-pdf",
        "jpeg-script",
        "pdf-script",
        "pdf-long-tail",
        "pdf-html",
    ],
)
def test_files_that_are_two_things_at_once_are_refused(data: bytes) -> None:
    with pytest.raises(FileRefusedError) as raised:
        identify(io.BytesIO(data))
    assert raised.value.refusal is Refusal.MIXED_CONTENT


def test_a_photo_loses_its_metadata_and_keeps_its_orientation(tmp_path: Path) -> None:
    original = samples.photo_with_metadata(orientation=6)
    assert samples.CAMERA_OWNER.encode() in original
    result = cleaned(original, tmp_path)
    for secret in (samples.CAMERA_OWNER, samples.GPS_LATITUDE, "private comment", "Exif"):
        assert secret.encode() not in result
    with Image.open(io.BytesIO(result)) as picture:
        assert picture.format == "JPEG"
        assert picture.size == (20, 40)
        assert not picture.getexif()


@pytest.mark.parametrize("wrapped", [False, True])
def test_a_photo_inside_a_pdf_loses_its_metadata_too(tmp_path: Path, wrapped: bool) -> None:
    # Phones append a second picture after the end of the first, with its own metadata.
    photo = samples.photo_with_metadata() + samples.photo_with_metadata()
    data = samples.photo_pdf(photo, wrapped=wrapped)
    with pikepdf.open(io.BytesIO(cleaned(data, tmp_path))) as pdf:
        picture = pdf.pages[0].obj.Resources.XObject.Im0
        stored = picture.read_raw_bytes()
        assert str(picture.Filter) == "/DCTDecode"
    for secret in (samples.CAMERA_OWNER, samples.GPS_LATITUDE, "private comment", "Exif"):
        assert secret.encode() in photo
        assert secret.encode() not in stored
    with Image.open(io.BytesIO(stored)) as result, Image.open(io.BytesIO(photo)) as before:
        assert result.convert("RGB").tobytes() == before.convert("RGB").tobytes()


def test_a_progressive_photo_keeps_every_scan() -> None:
    picture = Image.effect_mandelbrot((64, 48), (-3, -2.5, 2, 2.5), 50).convert("RGB")
    out = io.BytesIO()
    picture.save(out, format="JPEG", progressive=True, comment=b"private comment")
    kept = without_jpeg_details(out.getvalue())
    assert b"private comment" not in kept
    with Image.open(io.BytesIO(kept)) as result, Image.open(out) as before:
        assert result.tobytes() == before.tobytes()


def test_jpeg_2000_details_are_dropped() -> None:
    def box(kind: bytes, content: bytes) -> bytes:
        return struct.pack("!L", len(content) + 8) + kind + content

    start, codestream = box(b"jP  ", b"\r\n\x87\n"), box(b"jp2c", b"picture")
    assert (
        without_jpeg2000_details(start + box(b"uuid", b"where") + box(b"xml ", b"who") + codestream)
        == start + codestream
    )
    with pytest.raises(FileRefusedError):
        without_jpeg2000_details(start + struct.pack("!L", 900) + b"uuid")


def test_comments_inside_a_jpeg_2000_picture_are_dropped() -> None:
    noisy = Image.effect_noise((64, 48), 60).convert("RGB")
    for name in ("j2k", "jp2"):
        out = io.BytesIO()
        noisy.save(out, format="JPEG2000", comment=b"private comment", no_jp2=name == "j2k")
        assert b"private comment" in out.getvalue()
        kept = without_jpeg2000_details(out.getvalue())
        assert b"private comment" not in kept
        with Image.open(io.BytesIO(kept)) as result, Image.open(out) as before:
            assert result.tobytes() == before.tobytes()


def test_a_comment_in_one_part_of_a_jpeg_2000_picture_is_dropped() -> None:
    def part(comment: bytes) -> bytes:
        size = 12 + len(comment) + 2 + 4
        return b"\xff\x90" + struct.pack("!HHLBB", 10, 0, size, 0, 1) + comment + b"\xff\x93" + b"data"

    head = b"\xff\x4f\xff\x51" + struct.pack("!H", 4) + b"ok"
    comment = b"\xff\x64" + struct.pack("!HH", 8, 1) + b"home"
    assert without_jpeg2000_details(head + comment + part(comment) + b"\xff\xd9") == head + part(b"") + b"\xff\xd9"
    with pytest.raises(FileRefusedError):
        without_jpeg2000_details(head + part(b"")[:-3])


def test_details_nested_in_a_jpeg_2000_box_are_dropped() -> None:
    def box(kind: bytes, content: bytes) -> bytes:
        return struct.pack("!L", len(content) + 8) + kind + content

    start, size = box(b"jP  ", b"\r\n\x87\n"), box(b"ihdr", b"size")
    nested = start + box(b"jp2h", size + box(b"asoc", box(b"xml ", b"who") + size))
    assert without_jpeg2000_details(nested) == start + box(b"jp2h", size + box(b"asoc", size))
    deep = size
    for _ in range(40):
        deep = box(b"asoc", deep)
    with pytest.raises(FileRefusedError):
        without_jpeg2000_details(start + deep)


def test_the_small_second_picture_in_a_photo_is_dropped() -> None:
    photo = samples.image("JPEG")
    extension = b"\xff\xe0" + struct.pack("!H", 2 + 5 + 9) + b"JFXX\0" + b"thumbnail"
    kept = without_jpeg_details(photo[:2] + extension + photo[2:])
    assert b"JFXX" not in kept
    assert b"JFIF" in kept


def test_a_pdf_that_opens_without_a_password_is_kept_unencrypted(tmp_path: Path) -> None:
    result = cleaned(samples.protected_pdf(user=""), tmp_path)
    with pikepdf.open(io.BytesIO(result)) as pdf:
        assert not pdf.is_encrypted
        assert len(pdf.pages) == 1


def test_running_out_of_memory_is_a_final_answer(monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    def exhaust(*_: object) -> None:
        raise MemoryError

    monkeypatch.setattr(child, "apply_limits", lambda: None)
    monkeypatch.setattr("apps.documents.rebuild.pdfs.rebuild_pdf", exhaust)
    child.main("pdf", "source", "target")
    assert json.loads(capsys.readouterr().out) == {"refusal": Refusal.TOO_COMPLEX.value}


@pytest.mark.parametrize("data", [b"no picture", b"\xff\xd8\xff\xe1\xff\xffcut short"])
def test_a_damaged_photo_inside_a_pdf_is_refused(tmp_path: Path, data: bytes) -> None:
    assert refusal_of(samples.photo_pdf(data), tmp_path) is Refusal.DAMAGED


@pytest.mark.parametrize("kind", ["PNG", "WEBP"])
def test_transparency_is_kept_without_the_hidden_colours(tmp_path: Path, kind: str) -> None:
    picture = Image.new("RGBA", (10, 10), (1, 2, 3, 0))
    picture.paste((200, 0, 0, 255), (0, 0, 5, 10))
    out = io.BytesIO()
    picture.save(out, format=kind, **({"lossless": True, "exact": True} if kind == "WEBP" else {}))
    with Image.open(io.BytesIO(cleaned(out.getvalue(), tmp_path))) as result:
        assert result.mode == "RGBA"
        assert result.convert("RGBA").getpixel((9, 9))[3] == 0  # type: ignore[index]
        if kind == "PNG":
            assert result.getpixel((9, 9)) == (0, 0, 0, 0)


def test_data_after_the_picture_is_dropped(tmp_path: Path) -> None:
    assert b"stowaway" not in cleaned(samples.image("PNG") + b"stowaway" * 10, tmp_path)


@pytest.mark.parametrize("size", [(50_000, 50_000), (5_001, 5_000)], ids=["huge", "just-over"])
def test_a_pixel_bomb_is_refused_before_it_is_decoded(tmp_path: Path, size: tuple[int, int]) -> None:
    assert refusal_of(samples.pixel_bomb(*size), tmp_path) is Refusal.TOO_MANY_PIXELS


def test_a_damaged_picture_and_an_animation_are_refused(tmp_path: Path) -> None:
    assert refusal_of(samples.image("PNG")[:60], tmp_path) is Refusal.DAMAGED
    assert refusal_of(samples.animation(), tmp_path) is Refusal.ANIMATED


def test_an_ordinary_pdf_keeps_its_page(tmp_path: Path) -> None:
    with pikepdf.open(io.BytesIO(cleaned(samples.plain_pdf(), tmp_path))) as pdf:
        assert len(pdf.pages) == 1
        assert b"10 10 50 50 re f" in pdf.pages[0].Contents.read_bytes()


@pytest.mark.parametrize(
    ("data", "forbidden"),
    [
        (samples.script_pdf(), [b"hostile-script", b"/JavaScript", b"/JS", b"/OpenAction", b"/AA"]),
        (samples.launch_pdf(), [b"hostile-program", b"/Launch", b"/NotYetInvented"]),
        (samples.attachment_pdf(), [b"hostile-attachment", b"/EmbeddedFiles", b"/EF", b"/FileAttachment"]),
        (samples.form_pdf(), [b"hostile-form", b"/AcroForm", b"/OPI"]),
        (samples.titled_pdf(), [samples.CAMERA_OWNER.encode(), b"/Metadata", b"/Author"]),
        (samples.link_pdf("javascript:hostile()"), [b"javascript:"]),
        (samples.link_pdf(" \tJaVaScRiPt:hostile()"), [b"hostile"]),
        (samples.link_pdf("file:///etc/passwd"), [b"file:"]),
        (samples.link_pdf("https://example.invalid/\njavascript:x"), [b"javascript:"]),
    ],
    ids=["script", "launch", "attachment", "form", "author", "script-link", "spaced-link", "file-link", "split-link"],
)
def test_active_content_is_removed_from_a_pdf(tmp_path: Path, data: bytes, forbidden: list[bytes]) -> None:
    before = everything_in(data)
    after = everything_in(cleaned(data, tmp_path))
    assert any(text in before for text in forbidden)
    assert [text for text in forbidden if text in after] == []


def test_a_web_link_survives(tmp_path: Path) -> None:
    assert b"https://example.invalid/page" in everything_in(
        cleaned(samples.link_pdf("https://example.invalid/page"), tmp_path)
    )


@pytest.mark.parametrize(
    ("data", "refusal"),
    [
        (samples.external_stream_pdf(), Refusal.UNSAFE_STRUCTURE),
        (samples.sheltered_script_pdf(), Refusal.UNSAFE_STRUCTURE),
        (samples.huge_picture_pdf(), Refusal.TOO_MANY_PIXELS),
        (samples.protected_pdf(), Refusal.PASSWORD_PROTECTED),
        (samples.unpacking_pdf(65 * 2**20), Refusal.TOO_COMPLEX),
        (samples.unpacking_pdf(65 * 2**20, hidden=True), Refusal.TOO_COMPLEX),
        (samples.layered_pdf(), Refusal.TOO_COMPLEX),
        (samples.flat_picture_pdf(), Refusal.DAMAGED),
        (b"%PDF-1.7\nnot a document", Refusal.DAMAGED),
    ],
    ids=[
        "external-data",
        "sheltered-script",
        "huge-picture",
        "password",
        "bomb",
        "hidden-bomb",
        "many-filters",
        "flat-picture",
        "garbage",
    ],
)
def test_pdfs_that_cannot_be_made_safe_are_refused(tmp_path: Path, data: bytes, refusal: Refusal) -> None:
    assert refusal_of(data, tmp_path) is refusal


def test_the_rebuild_is_stopped_when_it_runs_too_long(tmp_path: Path) -> None:
    (tmp_path / "source").write_bytes(samples.plain_pdf())
    with pytest.raises(RebuildFailedError, match="time"):
        rebuild(tmp_path / "source", tmp_path / "target", FileKind.PDF, timeout=0.01)


def _start(code: str) -> subprocess.CompletedProcess[bytes]:
    root = str(Path(runner.__file__).resolve().parents[3])
    preamble = f"import sys; sys.path.insert(0, {root!r}); from apps.filestore.limits import apply_limits;"
    return subprocess.run([sys.executable, "-I", "-c", preamble + code], capture_output=True, check=False, timeout=60)


def test_the_process_cannot_use_more_memory_than_its_limit() -> None:
    allocate = "apply_limits(memory_bytes=300 * 2**20); data = bytearray({} * 2**20); print(len(data))"
    assert _start(allocate.format(20)).returncode == 0
    refused = _start(allocate.format(600))
    assert refused.returncode != 0
    assert b"MemoryError" in refused.stderr


def test_the_rebuild_process_receives_no_secret(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    seen: dict[str, dict[str, str]] = {}

    def record(command: list[str], *, env: dict[str, str], **_: object) -> subprocess.CompletedProcess[bytes]:
        seen["env"] = env
        return subprocess.CompletedProcess(command, 0, b'{"refusal": null}', b"")

    monkeypatch.setenv("BENEMS_SECRET_KEY", "x" * 60)
    monkeypatch.setattr(subprocess, "run", record)
    rebuild(tmp_path / "a", tmp_path / "b", FileKind.PDF)
    assert set(seen["env"]) <= {"SYSTEMROOT", "WINDIR"}


@pytest.mark.parametrize(
    ("name", "stem"),
    [
        ("Report card.pdf", "Report card"),
        ("..\\..\\windows\\system.exe", "system"),
        ("/etc/passwd", "passwd"),
        ("report\u202efdp.exe", "reportfdp"),
        ('a"b;c\r\nSet-Cookie: x.pdf', "a-b-c Set-Cookie- x"),
        ("Mũthoni Wanjikũ.jpeg", "Mũthoni Wanjikũ"),
        ("CON.pdf", "document"),
        ("nul.tar.gz.pdf", "document"),
        ("com1.report.pdf", "document"),
        ("Console.report.pdf", "Console.report"),
        ("...", "document"),
    ],
)
def test_file_names_are_cleaned(name: str, stem: str) -> None:
    assert clean_stem(name) == stem
    assert download_name(stem, FileKind.PDF) == f"{stem}.pdf"
