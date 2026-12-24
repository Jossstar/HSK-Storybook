# -*- coding: utf-8 -*-
"""V2 资源格式：编码、解析与严格校验。

严格遵循 docs/11-V2资源格式与安装规范.md：
  第 2 节 目录槽 HSD2      第 3 节 卡片表 BKC2     第 4 节 文本块
  第 5 节 音频块           第 6 节 图库 RGA2       第 7 节 封面 PRF2
  第 13.2 节 书册包 BKP2

本模块只提供纯函数，不读写仓库文件，不硬编码任何分区地址与预算。
错误一律抛 FormatError，带稳定的 code，供 C 与 JS 交叉验证时比对判定与原因。
"""
from __future__ import annotations

import struct
import zlib

# ---------------------------------------------------------------- 常量

ERASE = 0x1000
COMMIT_NONE = 0xFFFFFFFF
COMMIT_OK = 0xC0DEC0DE

PART_BOOKS_A = 0
PART_BOOKS_B = 1
PART_NONE = 0xFF
PART_LABELS = {PART_BOOKS_A: "books_a", PART_BOOKS_B: "books_b", PART_NONE: "none"}
PART_IDS = {"books_a": PART_BOOKS_A, "books_b": PART_BOOKS_B}

MAGIC_HSD2 = b"HSD2"
MAGIC_BKC2 = b"BKC2"
MAGIC_BKP2 = b"BKP2"
MAGIC_RGA2 = b"RGA2"
MAGIC_PRF2 = b"PRF2"
MAGIC_HSK2 = b"HSK2"
MAGIC_VPK1 = b"VPK1"

VERSION = 1

HSD2_HEADER_SIZE = 48
HSD2_ENTRY_SIZE = 48
HSD2_SLOT_SIZE = ERASE
HSD2_MAX_ENTRIES = 4
HSD2_ENTRY_DEFINED = 44          # 字段表覆盖到偏移 44，其后 4 B 契约未定义
HSD2_DATA_START = 0x2000         # books_a 数据块起点（两个目录槽之后）

BKC2_HEADER_SIZE = 32
BKC2_RECORD_SIZE = 32

BKP2_HEADER_SIZE = 32

RGA2_HEADER_SIZE = 60
RGA2_ENTRY_SIZE = 24
RGA2_TABLE_OFF = 0x1000
RGA2_MAX_IMAGES = 4096
RGA2_IMAGE_SIZES = {(56, 32), (192, 112)}

PRF2_HEADER_SIZE = 28
PRF2_IMAGE_OFF = 0x1000
PRF2_IMAGE_LEN = 240 * 320 * 2

CARD_COUNT_MIN = 2
CARD_COUNT_MAX = 61
BOOK_ID_MIN = 1
BOOK_ID_MAX = 0xFFFF
LEVELS = (1, 2)
IMAGE_ID_NONE = 0xFFFF
TEXT_FIELDS = 5
U32_MAX = 0xFFFFFFFF

FLAG_BOOK_VOICED = 0x0001
FLAG_CARD_AUDIO = 0x0001
FLAG_CARD_IMAGE = 0x0002
FLAG_CARD_COVER = 0x0004
FLAG_PROFILE_SHOW = 0x0001

# ---------------------------------------------------------------- 错误码

E_TRUNCATED = "E_TRUNCATED"
E_MAGIC = "E_MAGIC"
E_VERSION = "E_VERSION"
E_COUNT = "E_COUNT"
E_RANGE = "E_RANGE"
E_OVERFLOW = "E_OVERFLOW"
E_OVERLAP = "E_OVERLAP"
E_OOB = "E_OOB"
E_CRC = "E_CRC"
E_OWNER = "E_OWNER"
E_RESERVED = "E_RESERVED"
E_ALIGN = "E_ALIGN"
E_ENCODING = "E_ENCODING"
E_COMMIT = "E_COMMIT"
E_BUDGET = "E_BUDGET"
E_CROSS_PART = "E_CROSS_PART"
E_CARDID = "E_CARDID"
E_MISSING_IMAGE = "E_MISSING_IMAGE"


class FormatError(Exception):
    """格式校验失败。code 为稳定判定码，detail 为可读原因。"""

    def __init__(self, code, detail=""):
        self.code = code
        self.detail = detail
        super().__init__(f"{code}: {detail}" if detail else code)


# ---------------------------------------------------------------- 基础工具


def crc32(data):
    return zlib.crc32(data) & 0xFFFFFFFF


def align_up(value, align=ERASE):
    return (value + align - 1) // align * align


def sector_range(offset, length, align=ERASE):
    """返回 (首个扇区号, 末个扇区号)，按分区相对偏移，扇区号从 0 起。"""
    if length <= 0:
        return (offset // align, offset // align)
    first = offset // align
    last = (offset + length - 1) // align
    return (first, last)


def _need(data, size, what):
    if len(data) < size:
        raise FormatError(E_TRUNCATED, f"{what} 需要 {size} B，实际 {len(data)} B")


def _check_u32(name, value):
    if not 0 <= value <= U32_MAX:
        raise FormatError(E_OVERFLOW, f"{name}={value} 超出 u32")
    return value


def encode_role_id(role_id):
    if not isinstance(role_id, str) or not role_id:
        raise FormatError(E_ENCODING, "role_id 为空")
    try:
        raw = role_id.encode("ascii")
    except UnicodeEncodeError:
        raise FormatError(E_ENCODING, "role_id 必须为 ASCII")
    if len(raw) > 16:
        raise FormatError(E_RANGE, f"role_id 超过 16 B：{len(raw)}")
    return raw + b"\x00" * (16 - len(raw))


def decode_role_id(raw):
    if len(raw) != 16:
        raise FormatError(E_RANGE, "role_id 字段必须 16 B")
    cut = raw.split(b"\x00", 1)[0]
    if b"\x00" in raw[len(cut):].replace(b"\x00", b""):
        raise FormatError(E_ENCODING, "role_id NUL 之后存在多余字符")
    try:
        return cut.decode("ascii")
    except UnicodeDecodeError:
        raise FormatError(E_ENCODING, "role_id 必须为 ASCII")


def _reserved_zero(name, value):
    if value != 0:
        raise FormatError(E_RESERVED, f"{name} 必须为 0，实际 {value}")


# ---------------------------------------------------------------- RGB565


def decode_rgb565(blob, width, height):
    """RGB565 小端原始像素 -> RGB888 字节串（用于按解码后像素去重）。"""
    if len(blob) != width * height * 2:
        raise FormatError(E_RANGE, f"像素长度 {len(blob)} 与 {width}x{height} 不符")
    try:
        import numpy as np
    except Exception:  # pragma: no cover - numpy 缺失时退回纯 Python
        np = None
    if np is not None:
        arr = np.frombuffer(blob, dtype="<u2")
        r = (arr >> 11) & 0x1F
        g = (arr >> 5) & 0x3F
        b = arr & 0x1F
        out = np.empty(arr.size * 3, dtype=np.uint8)
        out[0::3] = (r * 255 + 15) // 31
        out[1::3] = (g * 255 + 31) // 63
        out[2::3] = (b * 255 + 15) // 31
        return out.tobytes()
    out = bytearray(width * height * 3)
    for i in range(width * height):
        v = blob[2 * i] | (blob[2 * i + 1] << 8)
        out[3 * i] = (((v >> 11) & 0x1F) * 255 + 15) // 31
        out[3 * i + 1] = (((v >> 5) & 0x3F) * 255 + 31) // 63
        out[3 * i + 2] = ((v & 0x1F) * 255 + 15) // 31
    return bytes(out)


def encode_rgb565(rgb, width, height):
    """RGB888 字节串 -> RGB565 小端原始像素，口径与 tools/pack.py image565 一致。"""
    if len(rgb) != width * height * 3:
        raise FormatError(E_RANGE, "RGB888 长度与尺寸不符")
    out = bytearray(width * height * 2)
    for i in range(width * height):
        r = rgb[3 * i] >> 3
        g = rgb[3 * i + 1] >> 2
        b = rgb[3 * i + 2] >> 3
        v = (r << 11) | (g << 5) | b
        out[2 * i] = v & 0xFF
        out[2 * i + 1] = (v >> 8) & 0xFF
    return bytes(out)


# ---------------------------------------------------------------- 文本块


def split_card_text(segment):
    """把一张卡片的文本片段拆成 5 个字段（zh/en/gloss/pinyin/category）。"""
    if not segment or segment[-1] != 0:
        raise FormatError(E_ENCODING, "卡片文本片段必须以 NUL 结尾")
    parts = segment[:-1].split(b"\x00")
    if len(parts) != TEXT_FIELDS:
        raise FormatError(E_ENCODING, f"卡片文本字段数应为 {TEXT_FIELDS}，实际 {len(parts)}")
    for raw in parts:
        try:
            raw.decode("utf-8")
        except UnicodeDecodeError:
            raise FormatError(E_ENCODING, "卡片文本不是合法 UTF-8")
    return [p.decode("utf-8") for p in parts]


def join_card_text(fields):
    if len(fields) != TEXT_FIELDS:
        raise FormatError(E_ENCODING, f"卡片文本字段数应为 {TEXT_FIELDS}")
    for text in fields:
        if "\x00" in text:
            raise FormatError(E_ENCODING, "字段内不得含 NUL")
    return ("\x00".join(fields) + "\x00").encode("utf-8")


def parse_text_block(data, records):
    """按记录校验文本块：范围、不重叠、无空洞、逐卡 CRC。"""
    total = len(data)
    cursor = 0
    for rec in records:
        off, length = rec["text_off"], rec["text_len"]
        if length == 0:
            raise FormatError(E_RANGE, f"card {rec['card_id']} text_len 为 0")
        if off + length > total:
            raise FormatError(E_OOB, f"card {rec['card_id']} 文本越界 {off}+{length}>{total}")
        if off != cursor:
            raise FormatError(E_OVERLAP, f"card {rec['card_id']} 文本偏移 {off} 不连续（期望 {cursor}）")
        segment = data[off:off + length]
        if crc32(segment) != rec["text_crc"]:
            raise FormatError(E_CRC, f"card {rec['card_id']} 文本片段 CRC 不符")
        split_card_text(segment)
        cursor = off + length
    if cursor != total:
        raise FormatError(E_RANGE, f"文本块尾部多余 {total - cursor} B")
    return True


# ---------------------------------------------------------------- 卡片记录

_REC = "<HHIHHBBHIIII"
_REC_FIELDS = ("card_id", "flags", "text_off", "text_len", "image_id",
               "audio_part", "reserved8", "reserved16",
               "audio_off", "audio_len", "audio_crc", "text_crc")


def encode_record(rec):
    return struct.pack(
        _REC,
        rec["card_id"], rec["flags"], rec["text_off"], rec["text_len"], rec["image_id"],
        rec["audio_part"], 0, 0,
        rec["audio_off"], rec["audio_len"], rec["audio_crc"], rec["text_crc"],
    )


def parse_record(raw):
    if len(raw) != BKC2_RECORD_SIZE:
        raise FormatError(E_TRUNCATED, "记录必须 32 B")
    values = struct.unpack(_REC, raw)
    rec = dict(zip(_REC_FIELDS, values))
    rec.pop("reserved8")
    rec.pop("reserved16")
    return rec


def _validate_record_common(rec, index, *, container):
    if rec["card_id"] != index:
        raise FormatError(E_RANGE, f"记录 {index} 的 card_id 为 {rec['card_id']}")
    if rec["flags"] & ~(FLAG_CARD_AUDIO | FLAG_CARD_IMAGE | FLAG_CARD_COVER):
        raise FormatError(E_RESERVED, f"card {index} flags 含未定义位 0x{rec['flags']:04x}")
    if bool(rec["flags"] & FLAG_CARD_COVER) != (index == 0):
        raise FormatError(E_RANGE, f"card {index} 封面位与 card_id 不符")
    if rec["text_len"] == 0:
        raise FormatError(E_RANGE, f"card {index} text_len 为 0")
    has_audio = bool(rec["flags"] & FLAG_CARD_AUDIO)
    if has_audio != (rec["audio_len"] > 0):
        raise FormatError(E_RANGE, f"card {index} 音频位与 audio_len 不符")
    has_image = bool(rec["flags"] & FLAG_CARD_IMAGE)
    if has_image != (rec["image_id"] != IMAGE_ID_NONE):
        raise FormatError(E_RANGE, f"card {index} 图像位与 image_id 不符")
    if not has_audio:
        if rec["audio_part"] != PART_NONE or rec["audio_off"] != 0 or rec["audio_crc"] != 0:
            raise FormatError(E_RANGE, f"card {index} 无音频但音频字段非空")
    elif container == "bkp2":
        if rec["audio_part"] != PART_NONE:
            raise FormatError(E_RANGE, f"card {index} 书册包 audio_part 必须为 0xFF")
    else:
        if rec["audio_part"] not in (PART_BOOKS_A, PART_BOOKS_B):
            raise FormatError(E_RANGE, f"card {index} audio_part 非法 {rec['audio_part']}")
    return rec


# ---------------------------------------------------------------- BKC2

_BKC2_HDR = "<4sHHBBHHHIIII"


def encode_bkc2(book_id, level, records, *, table_crc=None):
    if not BOOK_ID_MIN <= book_id <= BOOK_ID_MAX:
        raise FormatError(E_RANGE, f"book_id {book_id} 越界")
    if level not in LEVELS:
        raise FormatError(E_RANGE, f"level {level} 非法")
    if not CARD_COUNT_MIN <= len(records) <= CARD_COUNT_MAX:
        raise FormatError(E_COUNT, f"card_count {len(records)} 越界")
    header = bytearray(struct.pack(
        _BKC2_HDR, MAGIC_BKC2, VERSION, book_id, level, 0,
        len(records), BKC2_RECORD_SIZE, 0, 0, 0, 0, 0))
    body = b"".join(encode_record(r) for r in records)
    crc = crc32(bytes(header) + body) if table_crc is None else table_crc
    struct.pack_into("<I", header, 16, crc)
    return bytes(header) + body


def parse_bkc2(data, *, expect_book=None, expect_level=None, expect_cards=None):
    _need(data, BKC2_HEADER_SIZE, "BKC2 表头")
    (magic, version, book_id, level, r9, card_count, record_size, r14,
     table_crc, r20, r24, r28) = struct.unpack_from(_BKC2_HDR, data, 0)
    if magic != MAGIC_BKC2:
        raise FormatError(E_MAGIC, f"期望 BKC2，实际 {magic!r}")
    if version != VERSION:
        raise FormatError(E_VERSION, f"BKC2 version {version}")
    _reserved_zero("BKC2 reserved@9", r9)
    _reserved_zero("BKC2 reserved@14", r14)
    _reserved_zero("BKC2 reserved@20", r20)
    _reserved_zero("BKC2 reserved@24", r24)
    _reserved_zero("BKC2 reserved@28", r28)
    if record_size != BKC2_RECORD_SIZE:
        raise FormatError(E_RANGE, f"record_size 必须 32，实际 {record_size}")
    if not CARD_COUNT_MIN <= card_count <= CARD_COUNT_MAX:
        raise FormatError(E_COUNT, f"card_count {card_count} 越界")
    if not BOOK_ID_MIN <= book_id <= BOOK_ID_MAX:
        raise FormatError(E_RANGE, f"book_id {book_id} 越界")
    if level not in LEVELS:
        raise FormatError(E_RANGE, f"level {level} 非法")
    if expect_book is not None and book_id != expect_book:
        raise FormatError(E_OWNER, f"卡片表 book_id {book_id} 与目录 {expect_book} 不一致")
    if expect_level is not None and level != expect_level:
        raise FormatError(E_OWNER, f"卡片表 level {level} 与目录 {expect_level} 不一致")
    if expect_cards is not None and card_count != expect_cards:
        raise FormatError(E_OWNER, f"卡片表 card_count {card_count} 与目录 {expect_cards} 不一致")
    total = BKC2_HEADER_SIZE + card_count * BKC2_RECORD_SIZE
    if len(data) != total:
        raise FormatError(E_RANGE, f"BKC2 长度 {len(data)} 应为 {total}")
    header0 = bytearray(data[:BKC2_HEADER_SIZE])
    struct.pack_into("<I", header0, 16, 0)
    if crc32(bytes(header0) + data[BKC2_HEADER_SIZE:]) != table_crc:
        raise FormatError(E_CRC, "BKC2 table_crc 不符")
    records = []
    for i in range(card_count):
        rec = parse_record(data[BKC2_HEADER_SIZE + i * BKC2_RECORD_SIZE:
                                BKC2_HEADER_SIZE + (i + 1) * BKC2_RECORD_SIZE])
        records.append(_validate_record_common(rec, i, container="bkc2"))
    return {"book_id": book_id, "level": level, "card_count": card_count,
            "table_crc": table_crc, "records": records, "size": total}


# ---------------------------------------------------------------- BKP2

_BKP2_HDR = "<4sHHBBHHHIIII"


def encode_bkp2(book_id, level, records, content_version, text_block, audio_blobs):
    """生成书册包：表头 32 B + 记录 + 文本区 + 音频区。"""
    if not CARD_COUNT_MIN <= len(records) <= CARD_COUNT_MAX:
        raise FormatError(E_COUNT, f"card_count {len(records)} 越界")
    audio_area = b"".join(audio_blobs)
    voiced = any(r["audio_len"] for r in records)
    flags = FLAG_BOOK_VOICED if voiced else 0
    header = bytearray(struct.pack(
        _BKP2_HDR, MAGIC_BKP2, VERSION, book_id, level, flags,
        len(records), BKC2_RECORD_SIZE, 0,
        content_version, len(text_block), crc32(text_block), 0))
    struct.pack_into("<I", header, 28, crc32(bytes(header)))
    return bytes(header) + b"".join(encode_record(r) for r in records) + text_block + audio_area


def parse_bkp2(data, *, expect_book=None):
    _need(data, BKP2_HEADER_SIZE, "BKP2 表头")
    (magic, version, book_id, level, flags, card_count, record_size, r14,
     content_version, text_len, text_crc, header_crc) = struct.unpack_from(_BKP2_HDR, data, 0)
    if magic != MAGIC_BKP2:
        raise FormatError(E_MAGIC, f"期望 BKP2，实际 {magic!r}")
    if version != VERSION:
        raise FormatError(E_VERSION, f"BKP2 version {version}")
    _reserved_zero("BKP2 reserved@14", r14)
    if flags & ~FLAG_BOOK_VOICED:
        raise FormatError(E_RESERVED, f"BKP2 flags 含未定义位 0x{flags:04x}")
    if record_size != BKC2_RECORD_SIZE:
        raise FormatError(E_RANGE, f"record_size 必须 32，实际 {record_size}")
    if not CARD_COUNT_MIN <= card_count <= CARD_COUNT_MAX:
        raise FormatError(E_COUNT, f"card_count {card_count} 越界")
    if not BOOK_ID_MIN <= book_id <= BOOK_ID_MAX:
        raise FormatError(E_RANGE, f"book_id {book_id} 越界")
    if level not in LEVELS:
        raise FormatError(E_RANGE, f"level {level} 非法")
    if expect_book is not None and book_id != expect_book:
        raise FormatError(E_OWNER, f"书册包 book_id {book_id} 与期望 {expect_book} 不一致")
    header0 = bytearray(data[:BKP2_HEADER_SIZE])
    struct.pack_into("<I", header0, 28, 0)
    if crc32(bytes(header0)) != header_crc:
        raise FormatError(E_CRC, "BKP2 header_crc 不符")
    records_end = BKP2_HEADER_SIZE + card_count * BKC2_RECORD_SIZE
    text_end = records_end + text_len
    if len(data) < text_end:
        raise FormatError(E_TRUNCATED, "BKP2 文本区不完整")
    records = []
    for i in range(card_count):
        rec = parse_record(data[BKP2_HEADER_SIZE + i * BKC2_RECORD_SIZE:
                                BKP2_HEADER_SIZE + (i + 1) * BKC2_RECORD_SIZE])
        records.append(_validate_record_common(rec, i, container="bkp2"))
    text_block = data[records_end:text_end]
    if crc32(text_block) != text_crc:
        raise FormatError(E_CRC, "BKP2 文本区 CRC 不符")
    parse_text_block(text_block, records)
    audio_area = data[text_end:]
    cursor = 0
    audio_blobs = []
    for rec in records:
        if not rec["audio_len"]:
            audio_blobs.append(b"")
            continue
        off, length = rec["audio_off"], rec["audio_len"]
        if off + length > len(audio_area):
            raise FormatError(E_OOB, f"card {rec['card_id']} 音频越界")
        if off != cursor:
            raise FormatError(E_OVERLAP, f"card {rec['card_id']} 音频偏移 {off} 不连续（期望 {cursor}）")
        blob = audio_area[off:off + length]
        if crc32(blob) != rec["audio_crc"]:
            raise FormatError(E_CRC, f"card {rec['card_id']} 音频 CRC 不符")
        audio_blobs.append(blob)
        cursor = off + length
    if cursor != len(audio_area):
        raise FormatError(E_RANGE, f"音频区尾部多余 {len(audio_area) - cursor} B")
    voiced = bool(flags & FLAG_BOOK_VOICED)
    if voiced != any(r["audio_len"] for r in records):
        raise FormatError(E_RANGE, "BKP2 有声位与实际音频不符")
    return {"book_id": book_id, "level": level, "flags": flags, "voiced": voiced,
            "card_count": card_count, "content_version": content_version,
            "text_len": text_len, "text_crc": text_crc, "header_crc": header_crc,
            "records": records, "text_block": text_block,
            "audio_blobs": audio_blobs, "audio_len": len(audio_area),
            "size": len(data)}


def table_size_for(card_count):
    return BKC2_HEADER_SIZE + card_count * BKC2_RECORD_SIZE


# ---------------------------------------------------------------- HSD2

_HSD2_HDR = "<4sHHIIII16sII"
_HSD2_ENT = "<HBBHHIIIIIIIII"


def encode_hsd2_entry(entry):
    raw = struct.pack(
        _HSD2_ENT,
        entry["book_id"], entry["level"], entry["table_part"], entry["card_count"],
        entry["flags"], entry["table_off"], entry["table_len"], entry["table_crc"],
        entry["content_version"], entry["text_part"], entry["text_off"],
        entry["text_len"], entry["text_crc"], 0)
    # 契约声明条目 48 B，但字段表只覆盖到偏移 44；剩余 4 B 按保留 0 处理。
    return raw + b"\x00" * (HSD2_ENTRY_SIZE - HSD2_ENTRY_DEFINED)


def parse_hsd2_entry(raw):
    if len(raw) != HSD2_ENTRY_SIZE:
        raise FormatError(E_TRUNCATED, "目录条目必须 48 B")
    values = struct.unpack_from(_HSD2_ENT, raw, 0)
    tail = raw[HSD2_ENTRY_DEFINED:]
    if any(tail):
        raise FormatError(E_RESERVED, "目录条目偏移 44..48 必须为 0")
    (book_id, level, table_part, card_count, flags, table_off, table_len,
     table_crc, content_version, text_part, text_off, text_len, text_crc, reserved) = values
    _reserved_zero("目录条目 reserved", reserved)
    if not BOOK_ID_MIN <= book_id <= BOOK_ID_MAX:
        raise FormatError(E_RANGE, f"book_id {book_id} 越界")
    if level not in LEVELS:
        raise FormatError(E_RANGE, f"level {level} 非法")
    if table_part not in (PART_BOOKS_A, PART_BOOKS_B):
        raise FormatError(E_RANGE, f"table_part {table_part} 非法")
    if text_part not in (PART_BOOKS_A, PART_BOOKS_B):
        raise FormatError(E_RANGE, f"text_part {text_part} 非法")
    if not CARD_COUNT_MIN <= card_count <= CARD_COUNT_MAX:
        raise FormatError(E_COUNT, f"card_count {card_count} 越界")
    if flags & ~FLAG_BOOK_VOICED:
        raise FormatError(E_RESERVED, f"目录条目 flags 含未定义位 0x{flags:04x}")
    if table_off % ERASE:
        raise FormatError(E_ALIGN, f"table_off 0x{table_off:x} 未按 4 KiB 对齐")
    if text_off % ERASE:
        raise FormatError(E_ALIGN, f"text_off 0x{text_off:x} 未按 4 KiB 对齐")
    if table_len != table_size_for(card_count):
        raise FormatError(E_RANGE, f"table_len {table_len} 与 card_count {card_count} 不符")
    if text_len == 0:
        raise FormatError(E_RANGE, "text_len 为 0")
    return {"book_id": book_id, "level": level, "table_part": table_part,
            "card_count": card_count, "flags": flags, "table_off": table_off,
            "table_len": table_len, "table_crc": table_crc,
            "content_version": content_version, "text_part": text_part,
            "text_off": text_off, "text_len": text_len, "text_crc": text_crc}


def encode_hsd2(role_id, generation, gallery_generation, entries, books_bytes,
                commit=COMMIT_OK):
    if not 1 <= len(entries) <= HSD2_MAX_ENTRIES:
        raise FormatError(E_COUNT, f"entry_count {len(entries)} 越界")
    _check_u32("generation", generation)
    _check_u32("gallery_generation", gallery_generation)
    _check_u32("books_bytes", books_bytes)
    header = bytearray(struct.pack(
        _HSD2_HDR, MAGIC_HSD2, VERSION, len(entries), generation, gallery_generation,
        0, commit, encode_role_id(role_id), books_bytes, 0))
    body = b"".join(encode_hsd2_entry(e) for e in entries)
    struct.pack_into("<I", header, 16, crc32(bytes(header) + body))
    slot = bytearray(b"\xFF" * HSD2_SLOT_SIZE)
    used = len(header) + len(body)
    if used > HSD2_SLOT_SIZE:
        raise FormatError(E_RANGE, "目录槽内容超出 4 KiB")
    slot[:len(header)] = header
    slot[len(header):used] = body
    return bytes(slot)


def parse_hsd2(data, *, expect_role=None, require_commit=True):
    if len(data) != HSD2_SLOT_SIZE:
        raise FormatError(E_RANGE, f"目录槽必须 {HSD2_SLOT_SIZE} B，实际 {len(data)} B")
    (magic, version, entry_count, generation, gallery_generation, dir_crc, commit,
     role_raw, books_bytes, reserved) = struct.unpack_from(_HSD2_HDR, data, 0)
    if magic != MAGIC_HSD2:
        raise FormatError(E_MAGIC, f"期望 HSD2，实际 {magic!r}")
    if version != VERSION:
        raise FormatError(E_VERSION, f"HSD2 version {version}")
    if not 1 <= entry_count <= HSD2_MAX_ENTRIES:
        raise FormatError(E_COUNT, f"entry_count {entry_count} 越界")
    if not generation:
        raise FormatError(E_RANGE, '目录代次必须大于 0')
    _reserved_zero("HSD2 reserved", reserved)
    if commit not in (COMMIT_OK, COMMIT_NONE):
        raise FormatError(E_COMMIT, f"commit 0x{commit:08x} 非法")
    if require_commit and commit != COMMIT_OK:
        raise FormatError(E_COMMIT, "目录槽未提交")
    used = HSD2_HEADER_SIZE + entry_count * HSD2_ENTRY_SIZE
    header0 = bytearray(data[:HSD2_HEADER_SIZE])
    struct.pack_into("<I", header0, 16, 0)
    body = data[HSD2_HEADER_SIZE:used]
    if crc32(bytes(header0) + body) != dir_crc:
        raise FormatError(E_CRC, "HSD2 dir_crc 不符")
    if any(b != 0xFF for b in data[used:]):
        raise FormatError(E_RESERVED, "目录槽其余字节必须为 0xFF")
    role_id = decode_role_id(role_raw)
    if expect_role is not None and role_id != expect_role:
        raise FormatError(E_OWNER, f"目录 role_id {role_id} 与期望 {expect_role} 不一致")
    entries = [parse_hsd2_entry(body[i * HSD2_ENTRY_SIZE:(i + 1) * HSD2_ENTRY_SIZE])
               for i in range(entry_count)]
    seen = set()
    for e in entries:
        if e["book_id"] in seen:
            raise FormatError(E_RANGE, f"目录中 book_id {e['book_id']} 重复")
        seen.add(e["book_id"])
    spans = []
    for e in entries:
        for key in ('table', 'text'):
            spans.append((e[key+'_part'], e[key+'_off'], e[key+'_len'], f"{key}@{e['book_id']}"))
    check_no_overlap(spans)
    return {"role_id": role_id, "generation": generation,
            "gallery_generation": gallery_generation, "dir_crc": dir_crc,
            "commit": commit, "books_bytes": books_bytes, "entry_count": entry_count,
            "entries": entries, "size": HSD2_SLOT_SIZE}


def pick_active_directory(slots):
    """slots: [(slot_index, bytes)]。返回有效目录（commit 已提交、CRC 正确、代次最大）。"""
    best = None
    for index, raw in slots:
        try:
            info = parse_hsd2(raw, require_commit=True)
        except FormatError:
            continue
        if best is None or info["generation"] > best[1]["generation"]:
            best = (index, info)
    return best


# ---------------------------------------------------------------- RGA2

_RGA2_HDR = "<4sHHIIIIIIII16sI"
_RGA2_ENT = "<HHHHIIII"


def encode_rga2_entry(entry):
    return struct.pack(_RGA2_ENT, entry["image_id"], entry["width"], entry["height"],
                       entry["format"], entry["off"], entry["len"], entry["crc"], 0)


def encode_rga2(role_id, generation, images, commit=COMMIT_OK):
    """images: [{image_id,width,height,format,data}]，返回完整 RGA2 镜像。"""
    if not 1 <= len(images) <= RGA2_MAX_IMAGES:
        raise FormatError(E_COUNT, f"image_count {len(images)} 越界")
    entries = []
    blobs = bytearray()
    for img in images:
        entries.append({"image_id": img["image_id"], "width": img["width"],
                        "height": img["height"], "format": img["format"],
                        "off": len(blobs), "len": len(img["data"]),
                        "crc": crc32(img["data"])})
        blobs.extend(img["data"])
    table = b"".join(encode_rga2_entry(e) for e in entries)
    blobs_off = align_up(RGA2_TABLE_OFF + len(table))
    header = bytearray(struct.pack(
        _RGA2_HDR, MAGIC_RGA2, VERSION, len(images), generation, RGA2_TABLE_OFF,
        len(table), crc32(table), blobs_off, len(blobs), 0, commit,
        encode_role_id(role_id), 0))
    struct.pack_into("<I", header, 32, crc32(bytes(header)))
    image = bytearray(b"\xFF" * blobs_off)
    image[0:len(header)] = header
    image[RGA2_TABLE_OFF:RGA2_TABLE_OFF + len(table)] = table
    image[blobs_off:blobs_off + len(blobs)] = blobs
    total = align_up(blobs_off + len(blobs))
    if len(image) < total:
        image.extend(b"\xFF" * (total - len(image)))
    return bytes(image)


def parse_rga2(data, *, expect_role=None, require_commit=True):
    _need(data, RGA2_HEADER_SIZE, "RGA2 头部")
    (magic, version, image_count, generation, table_off, table_len, table_crc,
     blobs_off, blobs_len, header_crc, commit, role_raw, reserved) = struct.unpack_from(
        _RGA2_HDR, data, 0)
    if magic != MAGIC_RGA2:
        raise FormatError(E_MAGIC, f"期望 RGA2，实际 {magic!r}")
    if version != VERSION:
        raise FormatError(E_VERSION, f"RGA2 version {version}")
    _reserved_zero("RGA2 reserved", reserved)
    if not 1 <= image_count <= RGA2_MAX_IMAGES:
        raise FormatError(E_COUNT, f"image_count {image_count} 越界")
    if table_off != RGA2_TABLE_OFF:
        raise FormatError(E_RANGE, f"table_off 必须 0x1000，实际 0x{table_off:x}")
    if table_len != RGA2_ENTRY_SIZE * image_count:
        raise FormatError(E_RANGE, f"table_len {table_len} 与 image_count {image_count} 不符")
    if blobs_off % ERASE:
        raise FormatError(E_ALIGN, f"blobs_off 0x{blobs_off:x} 未按 4 KiB 对齐")
    if blobs_off < table_off + table_len:
        raise FormatError(E_OVERLAP, "图像表与图像数据重叠")
    if blobs_off + blobs_len > len(data):
        raise FormatError(E_OOB, "图像数据越出镜像")
    if commit not in (COMMIT_OK, COMMIT_NONE):
        raise FormatError(E_COMMIT, f"commit 0x{commit:08x} 非法")
    if require_commit and commit != COMMIT_OK:
        raise FormatError(E_COMMIT, "图库头未提交")
    header0 = bytearray(data[:RGA2_HEADER_SIZE])
    struct.pack_into("<I", header0, 32, 0)
    if crc32(bytes(header0)) != header_crc:
        raise FormatError(E_CRC, "RGA2 header_crc 不符")
    role_id = decode_role_id(role_raw)
    if expect_role is not None and role_id != expect_role:
        raise FormatError(E_OWNER, f"图库 role_id {role_id} 与期望 {expect_role} 不一致")
    table = data[table_off:table_off + table_len]
    if crc32(table) != table_crc:
        raise FormatError(E_CRC, "RGA2 table_crc 不符")
    blobs = data[blobs_off:blobs_off + blobs_len]
    entries = []
    seen_ids = set()
    spans = []
    for i in range(image_count):
        raw = table[i * RGA2_ENTRY_SIZE:(i + 1) * RGA2_ENTRY_SIZE]
        image_id, width, height, fmt, off, length, crc, res = struct.unpack(_RGA2_ENT, raw)
        _reserved_zero(f"图像条目 {i} reserved", res)
        if image_id == IMAGE_ID_NONE:
            raise FormatError(E_RANGE, "image_id 0xFFFF 为保留值")
        if image_id in seen_ids:
            raise FormatError(E_RANGE, f"image_id {image_id} 重复")
        seen_ids.add(image_id)
        if (width, height) not in RGA2_IMAGE_SIZES:
            raise FormatError(E_RANGE, f"图像尺寸 {width}x{height} 不受支持")
        if fmt not in (0, 1):
            raise FormatError(E_RANGE, f"图像格式 {fmt} 不受支持")
        expect = width * height * 2 + ((width * height + 7) // 8 if fmt == 1 else 0)
        if length != expect:
            raise FormatError(E_RANGE, f"图像 {image_id} 长度 {length} 应为 {expect}")
        if off + length > blobs_len:
            raise FormatError(E_OOB, f"图像 {image_id} 越出图像数据区")
        blob = blobs[off:off + length]
        if crc32(blob) != crc:
            raise FormatError(E_CRC, f"图像 {image_id} CRC 不符")
        spans.append((off, off + length, image_id))
        entries.append({"image_id": image_id, "width": width, "height": height,
                        "format": fmt, "off": off, "len": length, "crc": crc,
                        "data": blob})
    spans.sort()
    for (a0, a1, aid), (b0, b1, bid) in zip(spans, spans[1:]):
        if b0 < a1:
            raise FormatError(E_OVERLAP, f"图像 {aid} 与 {bid} 数据重叠")
    static = sum(e["width"] * e["height"] * 2 for e in entries)
    return {"role_id": role_id, "generation": generation, "image_count": image_count,
            "table_off": table_off, "table_len": table_len, "table_crc": table_crc,
            "blobs_off": blobs_off, "blobs_len": blobs_len, "header_crc": header_crc,
            "commit": commit, "entries": entries, "static_bytes": static,
            "image_bytes": align_up(blobs_off + blobs_len), "size": len(data)}


def check_gallery_budget(gallery, budgets):
    """静态图不超过 role_art_static，总占用不超过 role_art_total。"""
    static = gallery["static_bytes"]
    total = gallery["image_bytes"]
    overhead = total - static
    if static > budgets["role_art_static"]:
        raise FormatError(E_BUDGET,
                          f"静态图 {static} B 超过预算 {budgets['role_art_static']} B")
    if total > budgets["role_art_total"]:
        raise FormatError(E_BUDGET,
                          f"图库占用 {total} B 超过预算 {budgets['role_art_total']} B")
    if overhead > budgets["role_art_dynamic"]:
        raise FormatError(E_BUDGET,
                          f"图库管理开销 {overhead} B 超过预算 {budgets['role_art_dynamic']} B")
    return True


def check_images_present(records, gallery):
    ids = {e["image_id"] for e in gallery["entries"]}
    for rec in records:
        if rec["image_id"] != IMAGE_ID_NONE and rec["image_id"] not in ids:
            raise FormatError(E_MISSING_IMAGE,
                              f"card {rec['card_id']} 的 image_id {rec['image_id']} 不在本角色图库")
    return True


# ---------------------------------------------------------------- PRF2

_PRF2_HDR = "<4sHHIIIII"


def encode_prf2(image, flags=0, commit=COMMIT_OK):
    if len(image) != PRF2_IMAGE_LEN:
        raise FormatError(E_RANGE, f"封面图必须 {PRF2_IMAGE_LEN} B，实际 {len(image)} B")
    if flags & ~FLAG_PROFILE_SHOW:
        raise FormatError(E_RESERVED, f"PRF2 flags 含未定义位 0x{flags:04x}")
    header = bytearray(struct.pack(_PRF2_HDR, MAGIC_PRF2, VERSION, flags,
                                   PRF2_IMAGE_LEN, crc32(image), 0, commit, 0))
    struct.pack_into("<I", header, 16, crc32(bytes(header)))
    return bytes(header).ljust(PRF2_IMAGE_OFF, b'\xff') + image


def parse_prf2(data, *, require_commit=True):
    _need(data, PRF2_HEADER_SIZE, "PRF2 头部")
    (magic, version, flags, image_len, image_crc, header_crc, commit,
     reserved) = struct.unpack_from(_PRF2_HDR, data, 0)
    if magic != MAGIC_PRF2:
        raise FormatError(E_MAGIC, f"期望 PRF2，实际 {magic!r}")
    if version != VERSION:
        raise FormatError(E_VERSION, f"PRF2 version {version}")
    _reserved_zero("PRF2 reserved", reserved)
    if flags & ~FLAG_PROFILE_SHOW:
        raise FormatError(E_RESERVED, f"PRF2 flags 含未定义位 0x{flags:04x}")
    if image_len != PRF2_IMAGE_LEN:
        raise FormatError(E_RANGE, f"image_len 必须 {PRF2_IMAGE_LEN}，实际 {image_len}")
    if commit not in (COMMIT_OK, COMMIT_NONE):
        raise FormatError(E_COMMIT, f"commit 0x{commit:08x} 非法")
    if require_commit and commit != COMMIT_OK:
        raise FormatError(E_COMMIT, "封面头未提交")
    header0 = bytearray(data[:PRF2_HEADER_SIZE])
    struct.pack_into("<I", header0, 16, 0)
    if crc32(bytes(header0)) != header_crc:
        raise FormatError(E_CRC, "PRF2 header_crc 不符")
    image = data[PRF2_IMAGE_OFF:PRF2_IMAGE_OFF + image_len]
    if len(image) != image_len:
        raise FormatError(E_TRUNCATED, "封面图像不完整")
    if crc32(image) != image_crc:
        raise FormatError(E_CRC, "封面图像 CRC 不符")
    return {"flags": flags, "image_len": image_len, "image_crc": image_crc,
            "header_crc": header_crc, "commit": commit, "image": image}


# ---------------------------------------------------------------- 几何校验


def books_bounds_from_layout(layout):
    """从 layout_v2.load() 的结果取词书区容量，绝不硬编码。"""
    import sys
    import pathlib
    tools = pathlib.Path(__file__).resolve().parents[1]
    if str(tools) not in sys.path:
        sys.path.insert(0, str(tools))
    import layout_v2

    return {PART_BOOKS_A: layout_v2.by_label(layout, "books_a")["size"],
            PART_BOOKS_B: layout_v2.by_label(layout, "books_b")["size"]}


def check_block(part, offset, length, bounds, *, name="块"):
    """块必须 4 KiB 对齐、完全落在单个分区内、不越界。"""
    if part not in (PART_BOOKS_A, PART_BOOKS_B):
        raise FormatError(E_RANGE, f"{name} 分区标识 {part} 非法")
    if offset % ERASE:
        raise FormatError(E_ALIGN, f"{name} 偏移 0x{offset:x} 未按 4 KiB 对齐")
    if length <= 0:
        raise FormatError(E_RANGE, f"{name} 长度为 {length}")
    size = bounds[part]
    if offset + length > size:
        raise FormatError(E_OOB,
                          f"{name} 越出 {PART_LABELS[part]}：0x{offset:x}+{length} > {size}")
    return True


def check_no_overlap(spans):
    """spans: [(part, off, len, name)]，检查同分区内不重叠。"""
    ordered = sorted(spans, key=lambda s: (s[0], s[1]))
    for (p0, o0, l0, n0), (p1, o1, l1, n1) in zip(ordered, ordered[1:]):
        if p0 == p1 and o1 < o0 + l0:
            raise FormatError(E_OVERLAP, f"{n0} 与 {n1} 在 {PART_LABELS[p0]} 重叠")
    return True


def check_not_touching_cardid(part, offset, length, layout, *, name="块"):
    """块按分区寻址，天然不可能跨区；此处再确认绝对地址不落入 cardid。"""
    import sys
    import pathlib
    tools = pathlib.Path(__file__).resolve().parents[1]
    if str(tools) not in sys.path:
        sys.path.insert(0, str(tools))
    import layout_v2

    part_info = layout_v2.by_label(layout, PART_LABELS[part])
    cardid = layout_v2.by_label(layout, "cardid")
    start = part_info["start"] + offset
    end = start + length
    if start < cardid["start"] + cardid["size"] and end > cardid["start"]:
        raise FormatError(E_CARDID, f"{name} 触碰 cardid")
    if start < part_info["start"] or end > part_info["start"] + part_info["size"]:
        raise FormatError(E_CROSS_PART, f"{name} 跨出 {PART_LABELS[part]}")
    return True
