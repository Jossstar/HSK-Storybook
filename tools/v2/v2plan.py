# -*- coding: utf-8 -*-
"""V2 安装规划器。

输入角色与 1..4 个 book_id，输出块级写入计划、目录槽内容与容量账单。
计费口径与硬约束严格按契约第 9 节，地址与预算一律来自 layout_v2。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

import layout_v2  # noqa: E402
from v2 import v2fmt  # noqa: E402

ERASE = v2fmt.ERASE
PART_BOOKS_A = v2fmt.PART_BOOKS_A
PART_BOOKS_B = v2fmt.PART_BOOKS_B
PART_LABELS = v2fmt.PART_LABELS
align_up = v2fmt.align_up

ROOT = pathlib.Path(__file__).resolve().parents[2]
REPORTS = ROOT / "reports"
STAGING = ROOT / "staging" / "v2"

DIR_SLOT_OFFSETS = (0x0000, 0x1000)
DIR_BYTES = 2 * ERASE

P_NO_BOOKS = "P_NO_BOOKS"
P_TOO_MANY_BOOKS = "P_TOO_MANY_BOOKS"
P_DUPLICATE_BOOK = "P_DUPLICATE_BOOK"
P_MIXED_ROLE = "P_MIXED_ROLE"
P_BAD_BOOK_ID = "P_BAD_BOOK_ID"
P_BAD_ROLE = "P_BAD_ROLE"
P_UNKNOWN_BOOK = "P_UNKNOWN_BOOK"
P_OVER_CAP = "P_OVER_CAP"
P_BLOCK_NO_FIT = "P_BLOCK_NO_FIT"
P_GALLERY_BUDGET = "P_GALLERY_BUDGET"
P_POLICY = "P_POLICY"


def check_capacity(books_bytes, budgets):
    """契约第 9 节硬约束的唯一判定入口：硬上限与保留空间同时成立。"""
    remaining = budgets["books_total"] - books_bytes
    over = max(books_bytes - budgets["install_hard_cap"],
               budgets["install_reserve_min"] - remaining, 0)
    if over:
        return {"ok": False, "reason": P_OVER_CAP, "over_bytes": over,
                "remaining_bytes": remaining}
    return {"ok": True, "reason": None, "over_bytes": 0,
            "remaining_bytes": remaining}


class PlanError(Exception):
    def __init__(self, code, detail=""):
        self.code = code
        self.detail = detail
        super().__init__(f"{code}: {detail}" if detail else code)


# ---------------------------------------------------------------- 规格归一


def spec_from_package(pkg, role_id=None):
    """由 parse_bkp2 的结果生成规划规格。"""
    blocks = [{"kind": "table", "book": pkg["book_id"], "card": None,
               "len": v2fmt.table_size_for(pkg["card_count"]), "crc": 0},
              {"kind": "text", "book": pkg["book_id"], "card": None,
               "len": pkg["text_len"], "crc": pkg["text_crc"]}]
    for rec in pkg["records"]:
        if rec["audio_len"]:
            blocks.append({"kind": "audio", "book": pkg["book_id"],
                           "card": rec["card_id"], "len": rec["audio_len"],
                           "crc": rec["audio_crc"]})
    return {"role_id": role_id, "book_id": pkg["book_id"], "level": pkg["level"],
            "card_count": pkg["card_count"], "content_version": pkg["content_version"],
            "voiced": pkg["voiced"], "text_len": pkg["text_len"],
            "text_crc": pkg["text_crc"], "records": pkg["records"],
            "blocks": blocks, "package": pkg}


def spec_from_scan(scan, role_id=None, content_version=1):
    """由 v2convert.scan_book 的缓存结果生成规划规格（不携带实体字节）。"""
    records = []
    for i, length in enumerate(scan["audio_lens"]):
        flags = v2fmt.FLAG_CARD_COVER if i == 0 else 0
        if length:
            flags |= v2fmt.FLAG_CARD_AUDIO
        records.append({"card_id": i, "flags": flags, "text_off": 0, "text_len": 1,
                        "image_id": v2fmt.IMAGE_ID_NONE, "audio_part": v2fmt.PART_NONE,
                        "audio_off": 0, "audio_len": length, "audio_crc": 0,
                        "text_crc": 0})
    blocks = [{"kind": "table", "book": scan["book_id"], "card": None,
               "len": v2fmt.table_size_for(scan["card_count"]), "crc": 0},
              {"kind": "text", "book": scan["book_id"], "card": None,
               "len": scan["text_len"], "crc": 0}]
    for rec in records:
        if rec["audio_len"]:
            blocks.append({"kind": "audio", "book": scan["book_id"],
                           "card": rec["card_id"], "len": rec["audio_len"], "crc": 0})
    return {"role_id": role_id, "book_id": scan["book_id"], "level": scan["level"],
            "card_count": scan["card_count"], "content_version": content_version,
            "voiced": scan["voiced"], "text_len": scan["text_len"], "text_crc": 0,
            "records": records, "blocks": blocks, "package": None}


def book_cost(spec):
    if "cost" not in spec:
        spec["aligned"] = [align_up(b["len"]) for b in spec["blocks"]]
        spec["cost"] = sum(spec["aligned"])
    return spec["cost"]


def simulate(specs, bounds, budgets):
    """与 plan_install 完全一致的放置与计费快速路径，不生成实体字节。

    供 v2sim 穷举组合使用；tests_v2 会抽样交叉校验它与 plan_install 一致。
    """
    a_size = bounds[PART_BOOKS_A]
    b_size = bounds[PART_BOOKS_B]
    a_cur = v2fmt.HSD2_DATA_START
    b_cur = 0
    closed_a = False
    closed_b = False
    blocks_bytes = 0
    a_blocks = 0
    b_blocks = 0
    for spec in specs:
        cost = book_cost(spec)
        if not closed_b and b_cur + cost <= b_size:
            b_cur += cost
            blocks_bytes += cost
            b_blocks += cost
            continue
        if not closed_a and a_cur + cost <= a_size:
            a_cur += cost
            blocks_bytes += cost
            a_blocks += cost
            continue
        for size in spec["aligned"]:
            if not closed_b and b_cur + size <= b_size:
                b_cur += size
                blocks_bytes += size
                b_blocks += size
                continue
            closed_b = True
            if not closed_a and a_cur + size <= a_size:
                a_cur += size
                blocks_bytes += size
                a_blocks += size
                continue
            closed_a = True
            frag = (b_size - b_cur) + (a_size - a_cur)
            return {"ok": False, "reason": P_BLOCK_NO_FIT,
                    "books_bytes": DIR_BYTES + blocks_bytes + frag,
                    "fragment_bytes": frag, "blocks_bytes": blocks_bytes,
                    "books_a_used": DIR_BYTES + a_blocks,
                    "books_b_used": b_blocks}
    frag = (b_size - b_cur if closed_b else 0) + (a_size - a_cur if closed_a else 0)
    books_bytes = DIR_BYTES + blocks_bytes + frag
    cap = check_capacity(books_bytes, budgets)
    return {"ok": cap["ok"], "reason": cap["reason"],
            "books_bytes": books_bytes, "fragment_bytes": frag,
            "blocks_bytes": blocks_bytes, "remaining_bytes": cap["remaining_bytes"],
            "books_a_used": DIR_BYTES + a_blocks, "books_b_used": b_blocks}


# ---------------------------------------------------------------- 请求校验


def validate_request(role_id, book_ids, available):
    """available: {book_id: spec}。返回 (specs, 错误)。错误为 PlanError。"""
    if not isinstance(role_id, str) or not role_id:
        raise PlanError(P_BAD_ROLE, "角色标识为空或非字符串")
    if not book_ids:
        raise PlanError(P_NO_BOOKS, "一次安装必须包含 1 至 4 册，当前为 0 册")
    max_books = 4
    if len(book_ids) > max_books:
        raise PlanError(P_TOO_MANY_BOOKS,
                        f"一次安装最多 {max_books} 册，当前 {len(book_ids)} 册")
    seen = set()
    for bid in book_ids:
        if not isinstance(bid, int) or isinstance(bid, bool):
            raise PlanError(P_BAD_BOOK_ID, f"book_id {bid!r} 不是整数")
        if not v2fmt.BOOK_ID_MIN <= bid <= v2fmt.BOOK_ID_MAX:
            raise PlanError(P_BAD_BOOK_ID, f"book_id {bid} 不在 1..65535")
        if bid in seen:
            raise PlanError(P_DUPLICATE_BOOK, f"book_id {bid} 重复")
        seen.add(bid)
    specs = []
    for bid in book_ids:
        spec = available.get(bid)
        if spec is None:
            raise PlanError(P_UNKNOWN_BOOK, f"角色 {role_id} 没有 book_id {bid}")
        if spec.get("role_id") not in (None, role_id):
            raise PlanError(P_MIXED_ROLE,
                            f"book_id {bid} 属于角色 {spec['role_id']}，与 {role_id} 混合")
        specs.append(spec)
    return specs


# ---------------------------------------------------------------- 布局与放置


def _place(specs, bounds):
    """按契约第 9 节优先顺序放置块。

    返回 (placed, fragment_bytes, failure)。placed 为块字典列表。
    优先：完整册放 books_b；放不下时 books_a 放整册；再放不下则逐块拆分，
    先 books_b 后 books_a。某分区一旦放不下后续块，其尾部计为不可用碎片。
    """
    a_size = bounds[PART_BOOKS_A]
    b_size = bounds[PART_BOOKS_B]
    a_cur = v2fmt.HSD2_DATA_START
    b_cur = 0
    closed_a = False
    closed_b = False
    placed = []
    for spec in specs:
        need = book_cost(spec)
        target = None
        if not closed_b and b_cur + need <= b_size:
            target = PART_BOOKS_B
        elif not closed_a and a_cur + need <= a_size:
            target = PART_BOOKS_A
        if target is not None:
            cursor = b_cur if target == PART_BOOKS_B else a_cur
            for blk in spec["blocks"]:
                size = align_up(blk["len"])
                placed.append(_mk(blk, target, cursor, size))
                cursor += size
            if target == PART_BOOKS_B:
                b_cur = cursor
            else:
                a_cur = cursor
            continue
        for blk in spec["blocks"]:
            size = align_up(blk["len"])
            if not closed_b and b_cur + size <= b_size:
                placed.append(_mk(blk, PART_BOOKS_B, b_cur, size))
                b_cur += size
                continue
            closed_b = True
            if not closed_a and a_cur + size <= a_size:
                placed.append(_mk(blk, PART_BOOKS_A, a_cur, size))
                a_cur += size
                continue
            closed_a = True
            frag = (b_size - b_cur) + (a_size - a_cur)
            return placed, frag, {
                "code": P_BLOCK_NO_FIT,
                "detail": (f"book {blk['book']} 的 {blk['kind']} 块（{blk['len']} B，"
                           f"对齐后 {size} B）在 books_a 与 books_b 都放不下"),
                "block": {"kind": blk["kind"], "book": blk["book"], "card": blk["card"]},
            }
    frag = 0
    if closed_b:
        frag += b_size - b_cur
    if closed_a:
        frag += a_size - a_cur
    return placed, frag, None


def _mk(blk, part, off, size):
    first, last = v2fmt.sector_range(off, blk["len"])
    return {"kind": blk["kind"], "book": blk["book"], "card": blk["card"],
            "part": part, "part_label": PART_LABELS[part], "off": off,
            "len": blk["len"], "aligned": size, "crc": blk["crc"],
            "erase_sectors": [first, last], "erase_bytes": (last - first + 1) * ERASE}


# ---------------------------------------------------------------- 目录槽


def choose_slot(current):
    """current: {0: bytes|None, 1: bytes|None}。返回 (slot, generation, 旧代次信息)。"""
    infos = {}
    for index in (0, 1):
        raw = (current or {}).get(index)
        if not raw:
            continue
        try:
            infos[index] = v2fmt.parse_hsd2(raw, require_commit=True)
        except v2fmt.FormatError:
            infos[index] = None
    valid = {k: v for k, v in infos.items() if v is not None}
    if not valid:
        return 0, 1, None
    if len(valid) == 2:
        slot = min(valid, key=lambda k: valid[k]["generation"])
    else:
        slot = 1 - next(iter(valid))
    generation = max(v["generation"] for v in valid.values()) + 1
    return slot, generation, valid


# ---------------------------------------------------------------- 主入口


def plan_install(role_id, book_ids, layout, *, available, gallery=None,
                 current=None, current_blocks=(), encode=True,
                 gallery_generation=1):
    """生成安装计划。返回 dict，ok=False 时带 reason/detail/suggest_remove。"""
    layout_v2.validate(layout)
    budgets = layout["budgets"]
    bounds = v2fmt.books_bounds_from_layout(layout)
    result = {"format": "hsk-v2-install-plan", "version": 2, "role": role_id,
              "books": list(book_ids), "ok": False, "reason": None, "detail": "",
              "suggest_remove": [], "blocks": [], "directory": None,
              "gallery": None, "bill": None, "warnings": [], "write_order": []}
    try:
        specs = validate_request(role_id, book_ids, available)
    except PlanError as exc:
        result["reason"] = exc.code
        result["detail"] = exc.detail
        return result

    placed, frag, failure = _place(specs, bounds)
    if failure is not None:
        result["reason"] = failure["code"]
        result["detail"] = failure["detail"]
        result["blocks"] = placed
        result["suggest_remove"] = _suggest(specs, budgets, bounds)
        return result

    # 绝对地址、越界、跨区、cardid、重叠
    spans = []
    for blk in placed:
        v2fmt.check_block(blk["part"], blk["off"], blk["len"], bounds,
                          name=f"{blk['kind']}@{blk['book']}")
        v2fmt.check_not_touching_cardid(blk["part"], blk["off"], blk["len"], layout,
                                        name=f"{blk['kind']}@{blk['book']}")
        part_info = layout_v2.by_label(layout, blk["part_label"])
        blk["flash_start"] = part_info["start"] + blk["off"]
        blk["flash_end"] = blk["flash_start"] + blk["len"]
        blk["erase_flash"] = [part_info["start"] + blk["erase_sectors"][0] * ERASE,
                              part_info["start"] + (blk["erase_sectors"][1] + 1) * ERASE]
        spans.append((blk["part"], blk["off"], blk["aligned"],
                      f"{blk['kind']}@{blk['book']}/{blk['card']}"))
    v2fmt.check_no_overlap(spans)

    table_bytes = sum(b["aligned"] for b in placed if b["kind"] == "table")
    text_bytes = sum(b["aligned"] for b in placed if b["kind"] == "text")
    audio_bytes = sum(b["aligned"] for b in placed if b["kind"] == "audio")
    blocks_bytes = table_bytes + text_bytes + audio_bytes
    books_bytes = DIR_BYTES + blocks_bytes + frag
    books_total = budgets["books_total"]
    hard_cap = budgets["install_hard_cap"]
    reserve_min = budgets["install_reserve_min"]
    remaining = books_total - books_bytes

    a_used = DIR_BYTES + sum(b["aligned"] for b in placed if b["part"] == PART_BOOKS_A)
    b_used = sum(b["aligned"] for b in placed if b["part"] == PART_BOOKS_B)

    bill = {"dir_bytes": DIR_BYTES, "table_bytes": table_bytes,
            "text_bytes": text_bytes, "audio_bytes": audio_bytes,
            "blocks_bytes": blocks_bytes, "fragment_bytes": frag,
            "raw_block_bytes": sum(b["len"] for b in placed),
            "raw_books_bytes": DIR_BYTES + sum(b["len"] for b in placed),
            "books_bytes": books_bytes, "books_total": books_total,
            "install_hard_cap": hard_cap, "install_reserve_min": reserve_min,
            "remaining_bytes": remaining,
            "books_a_used": a_used, "books_a_size": bounds[PART_BOOKS_A],
            "books_a_free": bounds[PART_BOOKS_A] - a_used,
            "books_b_used": b_used, "books_b_size": bounds[PART_BOOKS_B],
            "books_b_free": bounds[PART_BOOKS_B] - b_used,
            "role_art_used": 0, "role_art_static": 0,
            "role_art_total": budgets["role_art_total"],
            "role_art_static_budget": budgets["role_art_static"]}
    if gallery is not None:
        bill["role_art_used"] = gallery["total_bytes"]
        bill["role_art_static"] = gallery["static_bytes"]
    result["bill"] = bill

    cap = check_capacity(books_bytes, budgets)
    if not cap["ok"]:
        result["reason"] = cap["reason"]
        result["detail"] = (f"词书区占用 {books_bytes} B 超过硬上限 {hard_cap} B "
                            f"（超出 {cap['over_bytes']} B），剩余 {remaining} B "
                            f"少于保留 {reserve_min} B")
        result["blocks"] = placed
        result["suggest_remove"] = _suggest(specs, budgets, bounds)
        return result

    if gallery is not None:
        if gallery["static_bytes"] > budgets["role_art_static"]:
            result["reason"] = P_GALLERY_BUDGET
            result["detail"] = (f"静态图 {gallery['static_bytes']} B 超过 "
                                f"{budgets['role_art_static']} B")
            return result
        if gallery["total_bytes"] > budgets["role_art_total"]:
            result["reason"] = P_GALLERY_BUDGET
            result["detail"] = (f"图库占用 {gallery['total_bytes']} B 超过 "
                                f"{budgets['role_art_total']} B")
            return result

    # 目录槽
    slot, generation, valid = choose_slot(current)
    entries = []
    slot_bytes = None
    dir_crc = 0
    for spec in specs:
        table_blk = next(b for b in placed
                         if b["kind"] == "table" and b["book"] == spec["book_id"])
        text_blk = next(b for b in placed
                        if b["kind"] == "text" and b["book"] == spec["book_id"])
        table_crc = table_blk["crc"]
        if encode and spec["package"] is not None:
            records = []
            for rec in spec["package"]["records"]:
                r = dict(rec)
                if rec["audio_len"]:
                    ablk = next(b for b in placed if b["kind"] == "audio"
                                and b["book"] == spec["book_id"]
                                and b["card"] == rec["card_id"])
                    r["audio_part"] = ablk["part"]
                    r["audio_off"] = ablk["off"]
                records.append(r)
            table_raw = v2fmt.encode_bkc2(spec["book_id"], spec["level"], records)
            table_crc = v2fmt.crc32(table_raw)
            table_blk["crc"] = table_crc
        entries.append({
            "book_id": spec["book_id"], "level": spec["level"],
            "table_part": table_blk["part"], "card_count": spec["card_count"],
            "flags": v2fmt.FLAG_BOOK_VOICED if spec["voiced"] else 0,
            "table_off": table_blk["off"], "table_len": table_blk["len"],
            "table_crc": table_crc, "content_version": spec["content_version"],
            "text_part": text_blk["part"], "text_off": text_blk["off"],
            "text_len": text_blk["len"], "text_crc": text_blk["crc"]})
    if encode:
        slot_bytes = v2fmt.encode_hsd2(role_id, generation, gallery_generation,
                                       entries, books_bytes)
        parsed = v2fmt.parse_hsd2(slot_bytes, expect_role=role_id)
        dir_crc = parsed["dir_crc"]
    result["directory"] = {
        "slot": slot, "off": DIR_SLOT_OFFSETS[slot], "len": v2fmt.HSD2_SLOT_SIZE,
        "generation": generation, "gallery_generation": gallery_generation,
        "commit": v2fmt.COMMIT_OK, "dir_crc": dir_crc, "books_bytes": books_bytes,
        "entries": entries,
        "erase_sectors": [DIR_SLOT_OFFSETS[slot] // ERASE,
                          DIR_SLOT_OFFSETS[slot] // ERASE],
        "encoded": bool(encode),
        "sha256": hashlib.sha256(slot_bytes).hexdigest() if slot_bytes else None,
        "hex": slot_bytes.hex() if slot_bytes else None,
    }

    if gallery is not None:
        art = layout_v2.by_label(layout, "role_art")
        result["gallery"] = {
            "partition": "role_art", "off": 0, "len": gallery["total_bytes"],
            "static_bytes": gallery["static_bytes"],
            "image_count": gallery["image_count"],
            "flash_start": art["start"], "flash_end": art["start"] + gallery["total_bytes"],
            "erase_sectors": [0, gallery["total_bytes"] // ERASE - 1],
            "header_sector": 0,
            "header_crc": gallery.get("header_crc"),
            "table_crc": gallery.get("table_crc"),
            "sha256": gallery.get("sha256"),
            "write_order": ["图像表与图像数据", "回读校验", "扇区 0 头部（含 commit）"],
        }

    # 旧代次保护与双备份提示
    valid = valid or {}
    if valid or current_blocks:
        old = []
        for info in valid.values():
            for e in info["entries"]:
                old.append((e["table_part"], e["table_off"], e["table_len"]))
                old.append((e["text_part"], e["text_off"], e["text_len"]))
        overlaps = []
        for part, off, length in old:
            for blk in placed:
                if blk["part"] == part and blk["off"] < off + length and off < blk["off"] + blk["aligned"]:
                    overlaps.append(f"{blk['kind']}@{blk['book']}")
        if overlaps:
            result["warnings"].append(
                "新代次块覆盖当前有效代次引用的块，断电可能需要重新同步；"
                "不得承诺无条件回滚")
        if current_blocks:
            for part, off, length in current_blocks:
                for blk in placed:
                    if blk["part"] == part and blk["off"] < off + length and off < blk["off"] + blk["aligned"]:
                        result["warnings"].append(
                            f"新块与既有数据在 {PART_LABELS[part]} 0x{off:x} 重叠，"
                            "断电可能需要重新同步")
        result["warnings"].append(
            "覆盖前使旧目录失效，断电可能需要重新同步")

    order = [{"step": i + 1, "target": "旧目录失效", "partition": "books_a",
              "off": DIR_SLOT_OFFSETS[s], "len": ERASE, "erase_sectors": [s, s],
              "action": "擦除旧槽并回读确认失效"} for i, s in enumerate(sorted(valid))]
    for blk in placed:
        order.append({"step": len(order) + 1, "target": "数据块",
                      "partition": blk["part_label"], "off": blk["off"],
                      "len": blk["len"], "crc": blk["crc"],
                      "erase_sectors": blk["erase_sectors"],
                      "action": "擦除 → 写入 → 回读校验"})
    for dest in (slot, 1 - slot):
        order.append({"step": len(order) + 1, "target": "目录槽",
                      "partition": "books_a", "off": DIR_SLOT_OFFSETS[dest],
                      "len": v2fmt.HSD2_SLOT_SIZE, "crc": dir_crc,
                      "erase_sectors": [dest, dest],
                      "action": "擦除 → 写入含 commit 的头部扇区 → 回读校验"})
    result["write_order"] = order
    result["blocks"] = placed
    result["ok"] = True
    result["reason"] = None
    result["detail"] = "计划通过"
    return result


def _suggest(specs, budgets, bounds):
    """超限时给出建议移除的册：从占用最大的册开始逐个移除直到能放下。"""
    remaining = list(specs)
    removed = []
    while len(remaining) > 1:
        biggest = max(remaining, key=book_cost)
        removed.append(biggest["book_id"])
        remaining = [s for s in remaining if s["book_id"] != biggest["book_id"]]
        placed, frag, failure = _place(remaining, bounds)
        if failure is not None:
            continue
        total = DIR_BYTES + sum(b["aligned"] for b in placed) + frag
        if total <= budgets["install_hard_cap"] and \
                budgets["books_total"] - total >= budgets["install_reserve_min"]:
            break
    return removed


# ---------------------------------------------------------------- 便捷封装


def load_staging_index(staging=STAGING):
    return json.loads((pathlib.Path(staging) / "index.json").read_text(encoding="utf-8"))


def plan_from_staging(role_id, book_ids, layout, staging=STAGING, **kwargs):
    """从 staging/v2 的实体文件生成计划（含真实 CRC 与目录槽字节）。"""
    staging = pathlib.Path(staging)
    index = load_staging_index(staging)
    role = next((r for r in index["roles"] if r["id"] == role_id), None)
    if role is None:
        raise PlanError(P_BAD_ROLE, f"staging 中没有角色 {role_id}")
    available = {}
    for item in role["books"]:
        raw = (staging / item["path"]).read_bytes()
        pkg = v2fmt.parse_bkp2(raw, expect_book=item["book"])
        available[item["book"]] = spec_from_package(pkg, role_id)
    gallery_raw = (staging / role["gallery"]["path"]).read_bytes()
    gallery = v2fmt.parse_rga2(gallery_raw, expect_role=role_id)
    gallery_info = {"image_count": gallery["image_count"],
                    "static_bytes": gallery["static_bytes"],
                    "total_bytes": gallery["image_bytes"],
                    "header_crc": gallery["header_crc"],
                    "table_crc": gallery["table_crc"],
                    "sha256": hashlib.sha256(gallery_raw).hexdigest()}
    for spec in available.values():
        v2fmt.check_images_present(spec["package"]["records"], gallery)
    return plan_install(role_id, book_ids, layout, available=available,
                        gallery=gallery_info, **kwargs)


def main(argv=None):
    ap = argparse.ArgumentParser(description="V2 安装规划器")
    ap.add_argument("--role", required=True)
    ap.add_argument("--book", type=int, action="append", default=[])
    ap.add_argument("--staging", default=str(STAGING))
    ap.add_argument("--out", default=None)
    args = ap.parse_args(argv)

    layout = layout_v2.load()
    plan = plan_from_staging(args.role, args.book, layout, args.staging)
    text = json.dumps(plan, ensure_ascii=False, indent=2) + "\n"
    if args.out:
        out = pathlib.Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp = out.with_suffix(out.suffix + ".tmp")
        tmp.write_text(text, encoding="utf-8", newline="\n")
        tmp.replace(out)
        print(f"计划已写入 {out}")
    print(f"角色 {plan['role']} 册 {plan['books']} 判定 "
          f"{'通过' if plan['ok'] else '拒绝'} {plan['reason'] or ''} {plan['detail']}")
    if plan["bill"]:
        print(f"词书区占用 {plan['bill']['books_bytes']} B，剩余 "
              f"{plan['bill']['remaining_bytes']} B，碎片 {plan['bill']['fragment_bytes']} B")
    if plan["suggest_remove"]:
        print(f"建议移除：{plan['suggest_remove']}")
    for w in plan["warnings"]:
        print(f"提示：{w}")
    return 0 if plan["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
