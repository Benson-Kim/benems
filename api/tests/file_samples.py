"""Sample files, ordinary and hostile, built in code so that no binary sample is stored in the repository."""

from __future__ import annotations

import io
import struct
import zipfile
import zlib

import pikepdf
from pikepdf import Array, Dictionary, Name, Pdf, String
from PIL import Image

GPS_LATITUDE = "1.2921S"
CAMERA_OWNER = "Asha Example"


def image(kind: str = "JPEG", size: tuple[int, int] = (40, 20), mode: str = "RGB", **options: object) -> bytes:
    picture = Image.new(mode, size, (200, 30, 30) if mode == "RGB" else (200, 30, 30, 128))
    out = io.BytesIO()
    picture.save(out, format=kind, **options)
    return out.getvalue()


def photo_with_metadata(orientation: int = 6) -> bytes:
    exif = Image.Exif()
    exif[0x0112] = orientation
    exif[0x013B] = CAMERA_OWNER
    exif.get_ifd(0x8825)[1] = "S"
    exif.get_ifd(0x8825)[0x1D] = GPS_LATITUDE
    return image("JPEG", (40, 20), exif=exif.tobytes(), comment=b"private comment")


def _png_chunk(kind: bytes, data: bytes) -> bytes:
    return struct.pack("!L", len(data)) + kind + data + struct.pack("!L", zlib.crc32(kind + data))


def pixel_bomb(width: int = 50_000, height: int = 50_000) -> bytes:
    """A few kilobytes that claim to be a picture of billions of pixels."""
    header = struct.pack("!LLBBBBB", width, height, 8, 2, 0, 0, 0)
    body = zlib.compress(b"\0" * 1_000_000, 9)
    return b"\x89PNG\r\n\x1a\n" + _png_chunk(b"IHDR", header) + _png_chunk(b"IDAT", body) + _png_chunk(b"IEND", b"")


def animation() -> bytes:
    frames = [Image.new("RGB", (8, 8), (shade, 0, 0)) for shade in (10, 200)]
    out = io.BytesIO()
    frames[0].save(out, format="WEBP", save_all=True, append_images=frames[1:])
    return out.getvalue()


def archive(name: str = "payload.txt") -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as package:
        package.writestr(name, "hidden")
    return out.getvalue()


def saved(pdf: Pdf) -> bytes:
    out = io.BytesIO()
    pdf.save(out, deterministic_id=True)
    return out.getvalue()


def _document() -> Pdf:
    pdf = Pdf.new()
    pdf.add_blank_page(page_size=(200, 200))
    return pdf


def plain_pdf() -> bytes:
    pdf = _document()
    pdf.pages[0].Contents = pdf.make_stream(b"BT ET 10 10 50 50 re f")
    return saved(pdf)


def link_pdf(uri: str) -> bytes:
    pdf = _document()
    action = Dictionary(S=Name.URI, URI=String(uri))
    pdf.pages[0].Annots = Array([Dictionary(Type=Name.Annot, Subtype=Name.Link, Rect=Array([0, 0, 9, 9]), A=action)])
    return saved(pdf)


def script_pdf() -> bytes:
    """Scripts on opening, in the name tree, on a page event and at the end of a chain of harmless jumps."""
    pdf = _document()
    script = Dictionary(S=Name.JavaScript, JS=String("app.alert('hostile-script')"))
    pdf.Root.OpenAction = pdf.make_indirect(script)
    pdf.Root.Names = Dictionary(JavaScript=Dictionary(Names=Array([String("run"), pdf.make_indirect(script)])))
    page = pdf.pages[0].obj
    page.AA = Dictionary(O=script)
    jump = Dictionary(S=Name.GoTo, D=Array([page, Name.Fit]), Next=Array([script]))
    page.Annots = Array([Dictionary(Type=Name.Annot, Subtype=Name.Link, Rect=Array([0, 0, 9, 9]), A=jump)])
    return saved(pdf)


def launch_pdf() -> bytes:
    pdf = _document()
    launch = Dictionary(S=Name.Launch, F=String("hostile-program.exe"))
    unknown = Dictionary(S=Name.NotYetInvented, F=String("hostile-program.exe"))
    pdf.pages[0].Annots = Array(
        [
            Dictionary(Type=Name.Annot, Subtype=Name.Link, Rect=Array([0, 0, 9, 9]), A=launch),
            Dictionary(Type=Name.Annot, Subtype=Name.Link, Rect=Array([0, 0, 9, 9]), A=unknown),
        ]
    )
    return saved(pdf)


def attachment_pdf() -> bytes:
    pdf = _document()
    pdf.attachments["payload.exe"] = b"hostile-attachment"
    payload = pdf.make_stream(b"hostile-attachment", {"/Type": Name.EmbeddedFile})
    spec = Dictionary(Type=Name.Filespec, F=String("payload.exe"), EF=Dictionary(F=payload))
    pdf.pages[0].Annots = Array(
        [Dictionary(Type=Name.Annot, Subtype=Name.FileAttachment, Rect=Array([0, 0, 9, 9]), FS=spec)]
    )
    pdf.Root.Elsewhere = payload
    return saved(pdf)


def titled_pdf() -> bytes:
    pdf = _document()
    pdf.docinfo["/Author"] = CAMERA_OWNER
    with pdf.open_metadata() as metadata:
        metadata["dc:creator"] = [CAMERA_OWNER]
    return saved(pdf)


def external_stream_pdf() -> bytes:
    pdf = _document()
    pdf.pages[0].Contents = pdf.make_stream(b"", {"/F": String("//server.example.invalid/share/file")})
    return saved(pdf)


def sheltered_script_pdf() -> bytes:
    """A banned key placed where a font name is expected."""
    pdf = _document()
    fonts = Dictionary()
    fonts["/OpenAction"] = Dictionary(S=Name.JavaScript, JS=String("hostile-script"))
    pdf.pages[0].obj.Resources = Dictionary(Font=fonts)
    return saved(pdf)


def huge_picture_pdf() -> bytes:
    pdf = _document()
    picture = pdf.make_stream(
        zlib.compress(b"\0" * 1000),
        {
            "/Type": Name.XObject,
            "/Subtype": Name.Image,
            "/Width": 100_000,
            "/Height": 100_000,
            "/BitsPerComponent": 8,
            "/ColorSpace": Name.DeviceGray,
            "/Filter": Name.FlateDecode,
        },
    )
    pdf.pages[0].obj.Resources = Dictionary(XObject=Dictionary(Im0=picture))
    return saved(pdf)


def protected_pdf(user: str = "reader-word") -> bytes:
    """With an empty ``user`` word the file is encrypted, yet anyone can open it."""
    out = io.BytesIO()
    _document().save(out, encryption=pikepdf.Encryption(owner="owner-word", user=user))
    return out.getvalue()


def photo_pdf(photo: bytes, *, wrapped: bool = False) -> bytes:
    """A page showing a photo, whose stored bytes may be compressed once more, as some programs do."""
    pdf = _document()
    picture = pdf.make_stream(
        zlib.compress(photo) if wrapped else photo,
        {
            "/Type": Name.XObject,
            "/Subtype": Name.Image,
            "/Width": 40,
            "/Height": 20,
            "/BitsPerComponent": 8,
            "/ColorSpace": Name.DeviceRGB,
            "/Filter": Array([Name.FlateDecode, Name.DCTDecode]) if wrapped else Name.DCTDecode,
        },
    )
    pdf.pages[0].obj.Resources = Dictionary(XObject=Dictionary(Im0=picture))
    pdf.pages[0].Contents = pdf.make_stream(b"40 0 0 20 0 0 cm /Im0 Do")
    return saved(pdf)


def _as_written(pdf: Pdf) -> bytes:
    """Saved with every stream exactly as it was made."""
    out = io.BytesIO()
    pdf.save(out, compress_streams=False, stream_decode_level=pikepdf.StreamDecodeLevel.none)
    return out.getvalue()


def form_pdf() -> bytes:
    pdf = _document()
    pdf.Root.AcroForm = Dictionary(Fields=Array([Dictionary(FT=Name.Tx, T=String("hostile-form"))]))
    drawing = pdf.make_stream(b"", {"/Type": Name.XObject, "/Subtype": Name.Form, "/BBox": Array([0, 0, 9, 9])})
    drawing["/OPI"] = Dictionary(F=String("//server.example.invalid/share/hostile-form"))
    pdf.pages[0].obj.Resources = Dictionary(XObject=Dictionary(Fm0=drawing))
    return saved(pdf)


def unpacking_pdf(size: int, *, hidden: bool = False) -> bytes:
    """A small stream that unpacks to ``size`` bytes, possibly behind a harmless first encoding."""
    pdf = _document()
    packed = zlib.compress(b"\0" * size, 9)
    content = pdf.make_stream(packed.hex().encode() + b">" if hidden else packed)
    content["/Filter"] = Array([Name.ASCIIHexDecode, Name.FlateDecode]) if hidden else Name.FlateDecode
    pdf.pages[0].Contents = content
    return _as_written(pdf)


def layered_pdf() -> bytes:
    pdf = _document()
    content = pdf.make_stream(zlib.compress(zlib.compress(zlib.compress(b"q Q"))))
    content["/Filter"] = Array([Name.FlateDecode] * 3)
    pdf.pages[0].Contents = content
    return _as_written(pdf)


def flat_picture_pdf() -> bytes:
    pdf = _document()
    picture = pdf.make_stream(b"", {"/Type": Name.XObject, "/Subtype": Name.Image, "/Width": 0, "/Height": 20})
    pdf.pages[0].obj.Resources = Dictionary(XObject=Dictionary(Im0=picture))
    return saved(pdf)
