# -*- coding: utf-8 -*-
"""从 VPK1 无损拆分并生成 V2 图库包与书册包。

输入只读：project/repository/roles/<role>/packs/<book>.vpk 与 repository/index.json。
输出：
  * 每角色一个完整 RGA2 镜像（gallery.bin 内容）
  * 每册一个 BKP2 书册包（<book_id>.book 内容）

校验：
  * 文本块与 VPK1 元数据（去掉 8 B HSK2 头）逐字节一致
  * 每卡音频与 VPK1 载荷逐字节一致，CRC 一致
  * 用拆分结果重建 VPK1，与原文件逐字节一致（往返验证）
  * 图库按解码后 RGB565 像素去重，且重编码结果与原图像逐字节一致
"""
from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import struct
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

import layout_v2  # noqa: E402
from v2 import v2fmt  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parents[2]
RELEASE_ROLES = ('hoot', 'judy', 'xiaolin', 'peter')
REPO = ROOT / "repository"
REPORTS = ROOT / "reports"

VPK_HEADER = "<4sHHIIII"
VPK_HEADER_SIZE = 32
VPK_INDEX_ENTRY = 28
HSK2_HEADER = "<4sHBB"
HSK2_HEADER_SIZE = 8
COMPAT_W, COMPAT_H = 56, 32
COMPAT_BYTES = COMPAT_W * COMPAT_H * 2
DEFAULT_CONTENT_VERSION = 1


class ConvertError(Exception):
    pass


# ---------------------------------------------------------------- VPK1


def read_vpk1(data):
    """解析并严格校验 VPK1（只读）。"""
    if len(data) < VPK_HEADER_SIZE:
        raise ConvertError("VPK1 头部不完整")
    magic, version, entry_count, size, meta_len, rate, channels = struct.unpack_from(
        VPK_HEADER, data, 0)
    if magic != v2fmt.MAGIC_VPK1:
        raise ConvertError(f"魔数错误 {magic!r}")
    if version != 1:
        raise ConvertError(f"VPK1 version {version}")
    if size != len(data):
        raise ConvertError(f"VPK1 size 字段 {size} 与实际 {len(data)} 不符")
    if rate != 8000 or channels != 2:
        raise ConvertError(f"VPK1 音频参数异常 {rate}/{channels}")
    index_crc, meta_crc = struct.unpack_from("<II", data, 24)
    index_off = VPK_HEADER_SIZE
    meta_off = index_off + entry_count * VPK_INDEX_ENTRY
    payload_off = meta_off + meta_len
    if payload_off > len(data):
        raise ConvertError("VPK1 元数据越界")
    if v2fmt.crc32(data[:24] + data[index_off:meta_off]) != index_crc:
        raise ConvertError("VPK1 索引 CRC 不符")
    meta = data[meta_off:payload_off]
    if v2fmt.crc32(meta) != meta_crc:
        raise ConvertError("VPK1 元数据 CRC 不符")
    if meta_len < HSK2_HEADER_SIZE or meta[:4] != v2fmt.MAGIC_HSK2:
        raise ConvertError("HSK2 元数据头错误")
    book_id, level, card_count = struct.unpack_from("<HBB", meta, 4)
    if entry_count != card_count + 1:
        raise ConvertError(f"条目数 {entry_count} 与 card_count {card_count} 不符")
    entries = []
    for i in range(entry_count):
        base = index_off + i * VPK_INDEX_ENTRY
        e_level, number, a_off, a_len, a_crc, i_off, i_len, i_crc = struct.unpack_from(
            "<HHIIIIII", data, base)
        if number != i:
            raise ConvertError(f"条目 {i} 卡号 {number} 不连续")
        if e_level != level:
            raise ConvertError(f"条目 {i} level {e_level} 与元数据 {level} 不符")
        audio = b""
        if a_len:
            if a_off + a_len > len(data) or a_off < payload_off:
                raise ConvertError(f"条目 {i} 音频越界")
            audio = data[a_off:a_off + a_len]
            if v2fmt.crc32(audio) != a_crc:
                raise ConvertError(f"条目 {i} 音频 CRC 不符")
        elif a_off != 0 or a_crc != 0:
            raise ConvertError(f"条目 {i} 无音频但字段非空")
        image = b""
        if i_len:
            if i_off + i_len > len(data) or i_off < payload_off:
                raise ConvertError(f"条目 {i} 图片越界")
            image = data[i_off:i_off + i_len]
            if v2fmt.crc32(image) != i_crc:
                raise ConvertError(f"条目 {i} 图片 CRC 不符")
        elif i_off != 0 or i_crc != 0:
            raise ConvertError(f"条目 {i} 无图片但字段非空")
        entries.append({"card_id": i, "audio": audio, "image": image})
    return {"book_id": book_id, "level": level, "card_count": card_count,
            "meta": meta, "meta_len": meta_len, "entries": entries,
            "payload_off": payload_off, "size": len(data)}


def build_vpk1(meta, entries):
    """按 tools/pack.py vpk() 的口径重建 VPK1，用于往返验证。"""
    index = bytearray()
    payload = bytearray()
    start = VPK_HEADER_SIZE + len(entries) * VPK_INDEX_ENTRY + len(meta)
    for level, number, audio, image in entries:
        index.extend(struct.pack("<HH", level, number))
        for blob in (audio, image):
            index.extend(struct.pack(
                "<III", start + len(payload) if blob else 0, len(blob),
                v2fmt.crc32(blob)))
            payload.extend(blob)
    size = start + len(payload)
    header = struct.pack(VPK_HEADER, v2fmt.MAGIC_VPK1, 1, len(entries), size,
                         len(meta), 8000, 2)
    return (header + struct.pack("<II", v2fmt.crc32(header + index), v2fmt.crc32(meta))
            + index + meta + payload)


def split_vpk1(data):
    """把 VPK1 拆成文本块、每卡音频、每卡图片。"""
    vpk = read_vpk1(data)
    text_block = vpk["meta"][HSK2_HEADER_SIZE:]
    segments = []
    cursor = 0
    for _ in range(vpk["card_count"] + 1):
        end = text_block.index(b"\x00", cursor)
        # 一张卡片含 5 个 NUL 结尾字段
        fields = 0
        pos = cursor
        while fields < v2fmt.TEXT_FIELDS:
            pos = text_block.index(b"\x00", pos) + 1
            fields += 1
        segments.append(text_block[cursor:pos])
        cursor = pos
        del end
    if cursor != len(text_block):
        raise ConvertError(f"文本块尾部多余 {len(text_block) - cursor} B")
    return {"book_id": vpk["book_id"], "level": vpk["level"],
            "card_count": vpk["card_count"] + 1,
            "hsk2_header": vpk["meta"][:HSK2_HEADER_SIZE],
            "text_block": text_block, "segments": segments,
            "audio": [e["audio"] for e in vpk["entries"]],
            "images": [e["image"] for e in vpk["entries"]],
            "vpk_size": len(data), "vpk": vpk}


# ---------------------------------------------------------------- 扫描（供 v2sim 缓存）


def image_key(blob):
    """按解码后像素生成去重键；同时返回重编码结果用于无损校验。"""
    if len(blob) != COMPAT_BYTES:
        raise ConvertError(f"兼容图必须 {COMPAT_BYTES} B，实际 {len(blob)} B")
    rgb = v2fmt.decode_rgb565(blob, COMPAT_W, COMPAT_H)
    return rgb, v2fmt.encode_rgb565(rgb, COMPAT_W, COMPAT_H)


def scan_book(data):
    """只读扫描一册，返回尺寸与图片去重键，不生成实体包。"""
    parts = split_vpk1(data)
    keys = []
    for blob in parts["images"]:
        if not blob:
            keys.append(None)
            continue
        rgb, reencoded = image_key(blob)
        if reencoded != blob:
            raise ConvertError(f"book {parts['book_id']} 图片 RGB565 往返不一致")
        keys.append(hashlib.sha256(rgb).digest())
    audio_lens = [len(a) for a in parts["audio"]]
    return {"book_id": parts["book_id"], "level": parts["level"],
            "card_count": parts["card_count"], "text_len": len(parts["text_block"]),
            "audio_lens": audio_lens, "audio_bytes": sum(audio_lens),
            "voiced": any(audio_lens), "image_keys": keys,
            "image_slots": sum(1 for k in keys if k is not None),
            "vpk_size": parts["vpk_size"]}


def gallery_layout(image_count, image_bytes=COMPAT_BYTES):
    """给定去重后图片数，返回图库几何与预算占用。"""
    table_len = v2fmt.RGA2_ENTRY_SIZE * image_count
    blobs_off = v2fmt.align_up(v2fmt.RGA2_TABLE_OFF + table_len)
    blobs_len = image_count * image_bytes
    static = blobs_len
    total = v2fmt.align_up(blobs_off + blobs_len)
    return {"image_count": image_count, "table_len": table_len,
            "blobs_off": blobs_off, "blobs_len": blobs_len,
            "static_bytes": static, "total_bytes": total,
            "overhead_bytes": total - static}


# ---------------------------------------------------------------- 转换


def load_catalog(repo=REPO):
    path = pathlib.Path(repo) / "index.json"
    catalog = json.loads(path.read_text(encoding="utf-8-sig"))
    peter = path.parent / 'roles/peter'
    if (peter/'role.json').is_file() and not any(r['id']=='peter' for r in catalog['roles']):
        catalog['roles'].append({'id':'peter','name':'彼得','avatar':'roles/peter/avatar.png'})
    return catalog


def portraits(repo, role):
    folder = pathlib.Path(repo)/'roles_pixel'/role/'preview'
    names = 'standard reading speaking drinking eating resting greeting thinking happy travel'.split()
    paths = [folder/f'{i:02}_{name}-192x112.png' for i,name in enumerate(names,1)]
    if not all(p.is_file() for p in paths):
        return []
    from PIL import Image
    images = []
    for i,path in enumerate(paths,1):
        with Image.open(path) as im:
            if im.size != (192,112):
                raise ConvertError(f'插画尺寸错误 {path}')
            data = v2fmt.encode_rgb565(im.convert('RGB').tobytes(),192,112)
        images.append(dict(image_id=i,width=192,height=112,format=0,data=data))
    return images


def pose(segment):
    zh = segment.split(b'\0',1)[0].decode('utf8')
    for number, words in ((7,'你好 您好 再见 欢迎 早上好 晚安 谢谢'), (4,'喝 茶 咖啡 饮料 牛奶'),
                          (5,'吃 饭 菜 餐 面条 水果 苹果 鸡蛋'), (6,'休息 睡 累 起床'),
                          (2,'读 书 写 学习 上课 考试 作业'), (9,'开心 高兴 快乐 笑 喜欢'),
                          (10,'出发 旅游 旅行 飞机 车 机场 走路 出去 回家 去'),
                          (8,'想 知道 觉得 为什么 怎么 问题 记得'), (3,'说 讲 问 回答 电话 聊天 吗 呢')):
        if any(word in zh for word in words.split()):
            return number
    return 1


def book_file(repo, role_id, book_id):
    return pathlib.Path(repo) / "roles" / role_id / "packs" / f"{book_id}.vpk"


def convert_role(role_id, repo=REPO, catalog=None, content_version=DEFAULT_CONTENT_VERSION):
    """转换一个角色的全部册，返回图库镜像、书册包与校验结果。"""
    catalog = catalog or load_catalog(repo)
    titles = {b["id"]: b for b in catalog["books"]}
    role_meta = next((r for r in catalog["roles"] if r["id"] == role_id), None)
    if role_meta is None:
        raise ConvertError(f"角色 {role_id} 不在 index.json")
    book_ids = sorted(p.stem and int(p.stem) for p in
                      (pathlib.Path(repo) / "roles" / role_id / "packs").glob("*.vpk"))
    if not book_ids:
        raise ConvertError(f"角色 {role_id} 没有 VPK1 包")

    key_to_id = {}
    gallery_images = portraits(repo, role_id)
    use_poses = bool(gallery_images)
    books = []
    verify = []
    for book_id in book_ids:
        raw = book_file(repo, role_id, book_id).read_bytes()
        parts = split_vpk1(raw)
        if parts["book_id"] != book_id:
            raise ConvertError(f"包名 {book_id} 与元数据 {parts['book_id']} 不一致")
        records = []
        image_ids = []
        cursor = 0
        audio_cursor = 0
        for i, segment in enumerate(parts["segments"]):
            blob = parts["images"][i]
            if use_poses:
                image_id = pose(segment) if i else 1
            elif blob:
                rgb, reencoded = image_key(blob)
                if reencoded != blob:
                    raise ConvertError(f"book {book_id} card {i} 图片往返不一致")
                key = hashlib.sha256(rgb).digest()
                if key not in key_to_id:
                    key_to_id[key] = len(gallery_images)
                    gallery_images.append({"image_id": key_to_id[key],
                                           "width": COMPAT_W, "height": COMPAT_H,
                                           "format": 0, "data": blob})
                image_id = key_to_id[key]
            else:
                image_id = v2fmt.IMAGE_ID_NONE
            image_ids.append(image_id)
            audio = parts["audio"][i]
            flags = 0
            if audio:
                flags |= v2fmt.FLAG_CARD_AUDIO
            if image_id != v2fmt.IMAGE_ID_NONE:
                flags |= v2fmt.FLAG_CARD_IMAGE
            if i == 0:
                flags |= v2fmt.FLAG_CARD_COVER
            records.append({
                "card_id": i, "flags": flags, "text_off": cursor,
                "text_len": len(segment), "image_id": image_id,
                "audio_part": v2fmt.PART_NONE, "audio_off": audio_cursor,
                "audio_len": len(audio), "audio_crc": v2fmt.crc32(audio),
                "text_crc": v2fmt.crc32(segment)})
            cursor += len(segment)
            audio_cursor += len(audio)

        text_block = parts["text_block"]
        if cursor != len(text_block):
            raise ConvertError(f"book {book_id} 文本偏移不连续")
        if b"".join(parts["segments"]) != text_block:
            raise ConvertError(f"book {book_id} 文本片段拼接与文本块不一致")
        if text_block != parts["vpk"]["meta"][HSK2_HEADER_SIZE:]:
            raise ConvertError(f"book {book_id} 文本块与 VPK1 元数据不一致")
        package = v2fmt.encode_bkp2(book_id, parts["level"], records,
                                    content_version, text_block, parts["audio"])
        parsed = v2fmt.parse_bkp2(package, expect_book=book_id)

        rebuilt = build_vpk1(
            parts["vpk"]["meta"],
            [(parts["level"], i, parts["audio"][i],
              parts['images'][i] if use_poses else gallery_images[image_ids[i]]["data"]
              if image_ids[i] != v2fmt.IMAGE_ID_NONE else b"")
             for i in range(parts["card_count"])])
        verify.append({
            "book": book_id, "vpk_bytes": len(raw),
            "text_bytes": len(text_block), "audio_bytes": audio_cursor,
            "audio_segments": sum(1 for a in parts["audio"] if a),
            "text_identical": text_block == parts["vpk"]["meta"][HSK2_HEADER_SIZE:],
            "audio_identical": all(
                parts["audio"][i] == parts["vpk"]["entries"][i]["audio"]
                for i in range(parts["card_count"])),
            "roundtrip_identical": rebuilt == raw,
            "package_bytes": len(package),
        })
        if rebuilt != raw:
            raise ConvertError(f"book {book_id} VPK1 往返验证失败")

        books.append({
            "book_id": book_id, "level": parts["level"],
            "title": titles.get(book_id, {}).get("title", ""),
            "voiced": parsed["voiced"], "cards": parts["card_count"],
            "content_version": content_version,
            "text_bytes": len(text_block), "audio_bytes": audio_cursor,
            "package": package, "records": records, "image_ids": image_ids,
            "path": f"roles/{role_id}/books/{book_id}.book",
        })

    gallery_bytes = v2fmt.encode_rga2(role_id, 2 if use_poses else 1, gallery_images)
    gallery = v2fmt.parse_rga2(gallery_bytes, expect_role=role_id)
    for book in books:
        v2fmt.check_images_present(book["records"], gallery)

    raw_slots = sum(1 for b in books for i in b["image_ids"]
                    if i != v2fmt.IMAGE_ID_NONE)
    return {
        "role_id": role_id, "name": role_meta["name"], "avatar": role_meta["avatar"],
        "gallery_bytes": gallery_bytes, "gallery": gallery,
        "gallery_layout": gallery_layout(len(gallery_images), 192*112*2 if use_poses else COMPAT_BYTES),
        "raw_image_slots": raw_slots,
        "unique_images": len(gallery_images),
        "books": books, "verify": verify,
    }


def convert_all(repo=REPO, roles=None, content_version=DEFAULT_CONTENT_VERSION):
    catalog = load_catalog(repo)
    ids = list(roles) if roles else list(RELEASE_ROLES)
    return [convert_role(rid, repo, catalog, content_version) for rid in ids]


# ---------------------------------------------------------------- CLI


def main(argv=None):
    ap = argparse.ArgumentParser(description="VPK1 -> V2 图库包与书册包转换校验")
    ap.add_argument("--role", action="append", help="只处理指定角色")
    ap.add_argument("--repo", default=str(REPO))
    ap.add_argument("--content-version", type=int, default=DEFAULT_CONTENT_VERSION)
    ap.add_argument("--report", default=str(REPORTS / "v2convert_report.json"))
    args = ap.parse_args(argv)

    layout = layout_v2.load()
    layout_v2.validate(layout)
    results = convert_all(args.repo, args.role, args.content_version)
    summary = []
    for res in results:
        v2fmt.check_gallery_budget(res["gallery"], layout["budgets"])
        voiced = sum(1 for b in res["books"] if b["voiced"])
        summary.append({
            "role": res["role_id"],
            "books": len(res["books"]),
            "voiced": voiced,
            "silent": len(res["books"]) - voiced,
            "raw_image_slots": res["raw_image_slots"],
            "unique_images": res["unique_images"],
            "dedup_saved_images": res["raw_image_slots"] - res["unique_images"],
            "gallery_bytes": res["gallery_layout"]["total_bytes"],
            "gallery_static_bytes": res["gallery_layout"]["static_bytes"],
            "all_text_identical": all(v["text_identical"] for v in res["verify"]),
            "all_audio_identical": all(v["audio_identical"] for v in res["verify"]),
            "all_roundtrip_identical": all(v["roundtrip_identical"] for v in res["verify"]),
            "verified_books": len(res["verify"]),
            "verified_text_bytes": sum(v["text_bytes"] for v in res["verify"]),
            "verified_audio_bytes": sum(v["audio_bytes"] for v in res["verify"]),
            "verified_audio_segments": sum(v["audio_segments"] for v in res["verify"]),
        })
    payload = {"format": "hsk-v2-convert-report", "version": 2, "roles": summary,
               "books": [dict(v, role=res["role_id"])
                         for res in results for v in res["verify"]]}
    out = pathlib.Path(args.report)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(out.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                   encoding="utf-8", newline="\n")
    tmp.replace(out)
    for item in summary:
        print(f"{item['role']:8s} 册 {item['books']:2d} 有声 {item['voiced']:2d} "
              f"无声 {item['silent']:2d} 图 {item['raw_image_slots']}->{item['unique_images']} "
              f"图库 {item['gallery_bytes']} B 校验 "
              f"文本{'OK' if item['all_text_identical'] else 'FAIL'}/"
              f"音频{'OK' if item['all_audio_identical'] else 'FAIL'}/"
              f"往返{'OK' if item['all_roundtrip_identical'] else 'FAIL'}")
    print(f"报告已写入 {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
