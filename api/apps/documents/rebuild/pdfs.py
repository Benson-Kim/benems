"""Rebuild a PDF without anything that runs, launches, submits or carries another file.

Every object is visited, wherever it is attached, so an action cannot hide behind an unusual parent. The
result is read back and checked before it is accepted.
"""

from __future__ import annotations

import re
import zlib
from collections.abc import Callable, Iterator, Mapping
from pathlib import Path

import pikepdf

from apps.documents.domain.kinds import MAX_CLEAN_BYTES, MAX_IMAGE_PIXELS, FileRefusedError, Refusal
from apps.documents.rebuild.pictures import without_jpeg2000_details, without_jpeg_details

MAX_NODES = 2_000_000
MAX_FILTERS = 2
# The largest accepted picture in four colours of one byte each.
_MAX_PICTURE_BYTES = 4 * MAX_IMAGE_PIXELS
_CHUNK_BYTES = 1024 * 1024
_FLATE = frozenset({"/FlateDecode", "/Fl"})
# These cannot make data larger than it is stored.
_PLAIN = frozenset({"/ASCIIHexDecode", "/AHx", "/ASCII85Decode", "/A85"})
_SAFE_LINK = re.compile(r"(?:https?://|mailto:|tel:)[^\s\x00-\x1f\x7f]+", re.IGNORECASE)

# Keys that start an action, carry a file, or hold metadata, wherever they appear.
BANNED_KEYS = frozenset(
    {
        "/JS",
        "/JavaScript",
        "/OpenAction",
        "/AA",
        "/Launch",
        "/EF",
        "/EmbeddedFiles",
        "/AF",
        "/XFA",
        "/Collection",
        "/RichMediaContent",
        "/RichMediaSettings",
        "/Metadata",
        "/PieceInfo",
        # Form fields can hold scripts and submit targets; what was filled in stays visible on the page.
        "/AcroForm",
        # Names a file elsewhere that a printer would put in place of this picture.
        "/OPI",
    }
)
_ACTION_KEYS = ("/A", "/PA", "/Next")
_ACTIONS = frozenset(
    {
        "/JavaScript",
        "/Launch",
        "/SubmitForm",
        "/ImportData",
        "/ResetForm",
        "/GoToR",
        "/GoToE",
        "/GoToDp",
        "/GoTo3DView",
        "/Rendition",
        "/RichMediaExecute",
        "/Movie",
        "/Sound",
        "/Named",
        "/Hide",
        "/SetOCGState",
        "/Thread",
        "/Trans",
    }
)
_ACTIVE_ANNOTATIONS = frozenset({"/FileAttachment", "/RichMedia", "/Movie", "/Sound", "/Screen", "/3D"})
_NAMED_RESOURCES = frozenset(
    {"/Font", "/XObject", "/ExtGState", "/ColorSpace", "/Pattern", "/Shading", "/Properties", "/CharProcs"}
)


_PICTURE_FILTERS: Mapping[str, Callable[[bytes], bytes]] = {
    "/DCTDecode": without_jpeg_details,
    "/DCT": without_jpeg_details,
    "/JPXDecode": without_jpeg2000_details,
}
_CONTAINERS = (pikepdf.Array, pikepdf.Dictionary, pikepdf.Stream)


def _children(node: pikepdf.Object) -> list[pikepdf.Object]:
    if isinstance(node, pikepdf.Array):
        return list(node.as_list())
    return [node[key] for key in list(node.keys())]


def _containers(pdf: pikepdf.Pdf) -> Iterator[pikepdf.Object]:
    """Every array, dictionary and stream in the file, including those written inside another object."""
    pending: list[pikepdf.Object] = [pdf.trailer, *pdf.objects]
    seen = 0
    while pending:
        node = pending.pop()
        if not isinstance(node, _CONTAINERS):
            continue
        seen += 1
        if seen > MAX_NODES:
            raise FileRefusedError(Refusal.TOO_COMPLEX)
        yield node
        pending += [child for child in _children(node) if isinstance(child, _CONTAINERS) and not child.is_indirect]


def _name(node: pikepdf.Object, key: str) -> str:
    value = node.get(key)
    return str(value) if isinstance(value, pikepdf.Name) else ""


def _is_unsafe_action(node: pikepdf.Object) -> bool:
    kind = _name(node, "/S")
    if kind == "/URI" and "/URI" in node:
        return _SAFE_LINK.fullmatch(str(node["/URI"])) is None
    return kind in _ACTIONS


def _is_active_annotation(node: pikepdf.Object) -> bool:
    return isinstance(node, pikepdf.Dictionary) and "/Rect" in node and _name(node, "/Subtype") in _ACTIVE_ANNOTATIONS


def _unknown_action_keys(node: pikepdf.Object) -> list[str]:
    """Keys that hold an action of a type other than a jump inside the file or a web link."""
    found = []
    for key in _ACTION_KEYS:
        value = node.get(key)
        targets = value.as_list() if isinstance(value, pikepdf.Array) else [value]
        kinds = {_name(target, "/S") for target in targets if isinstance(target, pikepdf.Dictionary)}
        if kinds - {"", "/GoTo", "/URI"}:
            found.append(key)
    return found


def _refuse_unsupported(node: pikepdf.Object) -> None:
    if isinstance(node, pikepdf.Stream):
        # The stream's data, or the page it draws, would be fetched from another file or server.
        if "/F" in node or "/FFilter" in node or "/Ref" in node:
            raise FileRefusedError(Refusal.UNSAFE_STRUCTURE)
        if _name(node, "/Subtype") == "/Image" and _pixels(node) > MAX_IMAGE_PIXELS:
            raise FileRefusedError(Refusal.TOO_MANY_PIXELS)
        if len(_listed(node.get("/Filter"))) > MAX_FILTERS:
            raise FileRefusedError(Refusal.TOO_COMPLEX)
    if isinstance(node, pikepdf.Array):
        return
    for category in _NAMED_RESOURCES:
        # Fonts and images carry free-form names. One that matches a banned key cannot be told apart from an
        # attempt to shelter that key, so the file is refused instead of being quietly damaged.
        names = node.get(category)
        if isinstance(names, pikepdf.Dictionary) and BANNED_KEYS & set(names.keys()):
            raise FileRefusedError(Refusal.UNSAFE_STRUCTURE)


def _refuse_bombs(pdf: pikepdf.Pdf, node: pikepdf.Object) -> None:
    """Saving unpacks a stream through every one of its filters, so each stage is measured first."""
    if not isinstance(node, pikepdf.Stream):
        return
    filters = _listed(node.get("/Filter"))
    if not any(str(name) in _FLATE for name in filters):
        return
    longest = _MAX_PICTURE_BYTES if _name(node, "/Subtype") == "/Image" else MAX_CLEAN_BYTES
    data = node.read_raw_bytes()
    for position, name in enumerate(filters):
        if str(name) in _FLATE:
            _refuse_bomb(data, longest)
        elif str(name) not in _PLAIN:
            return
        if position + 1 < len(filters):
            data = _first_stage(pdf, node, data)


def _first_stage(pdf: pikepdf.Pdf, node: pikepdf.Object, data: bytes) -> bytes:
    """``data`` after the first of the stream's filters."""
    settings = _listed(node.get("/DecodeParms"))
    wrapped = pdf.make_stream(data)
    wrapped["/Filter"] = pikepdf.Array(_listed(node.get("/Filter"))[:1])
    if settings:
        wrapped["/DecodeParms"] = pikepdf.Array(settings[:1])
    return wrapped.read_bytes()


def _refuse_bomb(packed: bytes, longest: int) -> None:
    """Unpacks piece by piece and keeps nothing, so a small file cannot fill the memory first."""
    unpacker = zlib.decompressobj()
    size, rest = 0, packed
    try:
        while rest and not unpacker.eof:
            size += len(unpacker.decompress(rest, _CHUNK_BYTES))
            if size > longest:
                raise FileRefusedError(Refusal.TOO_COMPLEX)
            rest = unpacker.unconsumed_tail
    except zlib.error:
        # Readers show what they can of a cut-off stream, and what was unpacked so far is within bounds.
        return


def _pixels(image: pikepdf.Object) -> int:
    width, height = image.get("/Width", 0), image.get("/Height", 0)
    if not isinstance(width, int) or not isinstance(height, int):
        raise FileRefusedError(Refusal.DAMAGED)
    if width <= 0 or height <= 0:
        raise FileRefusedError(Refusal.DAMAGED)
    return width * height


def _is_clean(node: pikepdf.Object) -> bool:
    if isinstance(node, pikepdf.Array):
        return True
    return not (
        BANNED_KEYS & set(node.keys())
        or _is_unsafe_action(node)
        or _is_active_annotation(node)
        or _unknown_action_keys(node)
    )


def _clean(node: pikepdf.Object) -> None:
    if isinstance(node, pikepdf.Array):
        return
    if _is_unsafe_action(node) or _is_active_annotation(node):
        for key in list(node.keys()):
            del node[key]
        return
    for key in [*(BANNED_KEYS & set(node.keys())), *_unknown_action_keys(node)]:
        del node[key]
    if isinstance(node, pikepdf.Stream) and _name(node, "/Type") == "/EmbeddedFile":
        node.write(b"")


def _drop_active_annotations(node: pikepdf.Object) -> None:
    annotations = node.get("/Annots") if not isinstance(node, pikepdf.Array) else None
    if isinstance(annotations, pikepdf.Array):
        node["/Annots"] = pikepdf.Array([item for item in annotations.as_list() if not _is_active_annotation(item)])


def _clean_picture(pdf: pikepdf.Pdf, node: pikepdf.Object) -> None:
    """Cleans a picture stored as JPEG or JPEG 2000. Other filters around it are undone first."""
    if not isinstance(node, pikepdf.Stream):
        return
    filters = _listed(node.get("/Filter"))
    clean = _PICTURE_FILTERS.get(str(filters[-1])) if filters else None
    if clean is None:
        if any(str(name) in _PICTURE_FILTERS for name in filters):
            raise FileRefusedError(Refusal.UNSAFE_STRUCTURE)
        return
    settings = _listed(node.get("/DecodeParms"))
    data = node.read_raw_bytes()
    if len(filters) > 1:
        if str(filters[0]) not in _FLATE | _PLAIN:
            raise FileRefusedError(Refusal.UNSAFE_STRUCTURE)
        data = _first_stage(pdf, node, data)
        if len(data) > MAX_CLEAN_BYTES:
            raise FileRefusedError(Refusal.TOO_COMPLEX)
    last = settings[-1] if len(settings) == len(filters) else None
    parameters = last if isinstance(last, pikepdf.Dictionary) else None
    node.write(clean(data), filter=pikepdf.Name(str(filters[-1])), decode_parms=parameters)


def _listed(value: pikepdf.Object | None) -> list[pikepdf.Object]:
    if value is None:
        return []
    return list(value.as_list()) if isinstance(value, pikepdf.Array) else [value]


def _strip(pdf: pikepdf.Pdf) -> None:
    nodes = list(_containers(pdf))
    for node in nodes:
        _refuse_unsupported(node)
        _refuse_bombs(pdf, node)
        _drop_active_annotations(node)
    for node in nodes:
        _clean(node)
        _clean_picture(pdf, node)
    for owner, key in ((pdf.trailer, "/Info"), (pdf.Root, "/URI")):
        if key in owner:
            del owner[key]


def rebuild_pdf(source: Path, target: Path) -> None:
    try:
        with pikepdf.open(source) as pdf:
            if len(pdf.pages) == 0:
                raise FileRefusedError(Refusal.DAMAGED)
            _strip(pdf)
            # A file that opens without a password can still be encrypted, which would hide its contents from
            # every later check.
            pdf.save(target, encryption=False)
        with pikepdf.open(target) as rebuilt:
            if rebuilt.is_encrypted or not all(_is_clean(node) for node in _containers(rebuilt)):
                raise FileRefusedError(Refusal.UNSAFE_STRUCTURE)
    except pikepdf.PasswordError:
        raise FileRefusedError(Refusal.PASSWORD_PROTECTED) from None
    except (pikepdf.PdfError, ValueError, TypeError, KeyError, AttributeError, RuntimeError):
        raise FileRefusedError(Refusal.DAMAGED) from None
