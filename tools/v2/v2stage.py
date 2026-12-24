# -*- coding: utf-8 -*-
"""在 project/staging/v2 生成 V2 发布物与清单。

目录结构、manifest.json、index.json 字段严格按契约第 13.1、13.3、13.4 节。
所有文件先写临时文件再原子改名；不触碰 project/repository。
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
from v2 import v2convert, v2fmt  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parents[2]
REPO = ROOT / "repository"
STAGING = ROOT / "staging" / "v2"
V2_CSV = ROOT / "firmware" / "partitions_v2.csv"

PARTITION_TABLE_SIZE = 0xC00
ENTRY_MAGIC = 0x50AA
MD5_MAGIC = 0xEBEB
FIRMWARE_ADDRESS = {"bootloader": 0x000000, "partition-table": 0x008000, "app": 0x010000}


class StageError(Exception):
    pass


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def write_atomic(path, data):
    path = pathlib.Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data)
    tmp.replace(path)
    return path


# ---------------------------------------------------------------- 分区表


def parse_partition_csv(text):
    rows = []
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = [p.strip() for p in line.split(",")]
        if len(parts) < 5:
            raise StageError(f"分区表行无法解析：{line}")
        label = parts[0]
        ptype = int(parts[1], 0)
        subtype = int(parts[2], 0)
        offset = int(parts[3], 0)
        size = int(parts[4], 0)
        flags = int(parts[5], 0) if len(parts) > 5 and parts[5] else 0
        rows.append({"label": label, "type": ptype, "subtype": subtype,
                     "offset": offset, "size": size, "flags": flags})
    return rows


def build_partition_table(rows):
    """由 partitions_v2.csv 生成 ESP-IDF 分区表二进制（32 B 条目 + MD5 条目）。"""
    body = bytearray()
    for row in rows:
        label = row["label"].encode("ascii")
        if len(label) > 16:
            raise StageError(f"分区标签超过 16 B：{row['label']}")
        body.extend(struct.pack("<HBBII16sI", ENTRY_MAGIC, row["type"], row["subtype"],
                                row["offset"], row["size"],
                                label + b"\x00" * (16 - len(label)), row["flags"]))
    digest = hashlib.md5(bytes(body)).digest()
    body.extend(struct.pack("<H", MD5_MAGIC) + b"\xFF" * 14 + digest)
    if len(body) > PARTITION_TABLE_SIZE:
        raise StageError("分区表超出 4 KiB")
    return bytes(body) + b"\xFF" * (PARTITION_TABLE_SIZE - len(body))


# ---------------------------------------------------------------- 生成


def build_artifacts(repo=REPO, roles=None, content_version=v2convert.DEFAULT_CONTENT_VERSION,
                    app_path=None):
    layout = layout_v2.load()
    layout_v2.validate(layout)
    results = v2convert.convert_all(repo, roles, content_version)
    catalog = v2convert.load_catalog(repo)

    files = {}
    files["layout.json"] = layout_v2.render_web(layout).encode("utf-8")

    csv_text = V2_CSV.read_text(encoding="utf-8")
    if csv_text != layout_v2.render_csv(layout):
        raise StageError("firmware/partitions_v2.csv 与布局源不一致，请先运行 layout_v2.py --write")
    files["firmware/partition-table.bin"] = build_partition_table(parse_partition_csv(csv_text))

    bootloader = pathlib.Path(repo) / "firmware" / "bootloader.bin"
    if app_path:
        folder = pathlib.Path(app_path).parent
        if (folder / 'partition-table.bin').read_bytes() != files['firmware/partition-table.bin']:
            raise StageError('构建分区表与布局不一致')
        bootloader = folder / 'bootloader.bin'
    if not bootloader.is_file():
        raise StageError("缺少 repository/firmware/bootloader.bin")
    files["firmware/bootloader.bin"] = bootloader.read_bytes()
    if app_path:
        files["firmware/app.bin"] = pathlib.Path(app_path).read_bytes()

    roles_out = []
    for res in results:
        rid = res["role_id"]
        v2fmt.check_gallery_budget(res["gallery"], layout["budgets"])
        gpath = f"roles/{rid}/gallery.bin"
        gbytes = res["gallery_bytes"]
        if res['avatar'] != f'roles/{rid}/avatar.png':
            raise StageError('头像路径不符')
        standard = pathlib.Path(repo)/'roles_pixel'/rid/'raw/01_standard.png'
        files[res['avatar']] = (standard if standard.is_file() else pathlib.Path(repo)/res['avatar']).read_bytes()
        files[gpath] = gbytes
        books_out = []
        for book in res["books"]:
            bpath = book["path"]
            files[bpath] = book["package"]
            books_out.append({
                "book": book["book_id"], "audio": book["voiced"], "path": bpath,
                "size": len(book["package"]), "sha256": sha256(book["package"]),
                "contentVersion": book["content_version"],
                "textBytes": book["text_bytes"], "audioBytes": book["audio_bytes"],
                "cards": book["cards"]})
        roles_out.append({
            "id": rid, "name": res["name"], "avatar": res["avatar"],
            "gallery": {"path": gpath, "size": len(gbytes), "sha256": sha256(gbytes),
                        "images": res["unique_images"],
                        "staticBytes": res["gallery_layout"]["static_bytes"]},
            "books": books_out})

    firmware = []
    for name in ("bootloader", "partition-table", "app"):
        rel = f"firmware/{name}.bin"
        if rel in files:
            firmware.append({"name": name, "address": FIRMWARE_ADDRESS[name],
                             "path": rel, "size": len(files[rel]),
                             "sha256": sha256(files[rel])})

    index = {"format": "hsk-v2-index", "version": 2,
             "books": [b for b in catalog["books"]],
             "roles": roles_out, "firmware": firmware}
    files["index.json"] = (json.dumps(index, ensure_ascii=False, indent=2) + "\n").encode("utf-8")

    manifest = {"format": "hsk-v2-staging", "version": 2, "layout": "layout.json",
                "index": "index.json",
                "files": [{"path": p, "size": len(files[p]), "sha256": sha256(files[p])}
                          for p in sorted(files)]}
    return {"files": files, "manifest": manifest, "index": index,
            "results": results, "layout": layout}


def stage(out=STAGING, repo=REPO, roles=None,
          content_version=v2convert.DEFAULT_CONTENT_VERSION, app_path=None):
    out = pathlib.Path(out)
    if app_path is None and (out / 'firmware/app.bin').is_file():
        app_path = out / 'firmware/app.bin'
    art = build_artifacts(repo, roles, content_version, app_path)
    out.mkdir(parents=True, exist_ok=True)
    for rel in sorted(art["files"]):
        write_atomic(out / rel, art["files"][rel])
    # 未列出的文件由 verify_staging 报错，不删除用户数据。
    write_atomic(out / "manifest.json",
                 (json.dumps(art["manifest"], ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    return art


# ---------------------------------------------------------------- 校验


def verify_staging(out=STAGING, *, layout=None):
    """按契约第 10 节校验暂存目录。返回问题列表，空列表表示通过。"""
    out = pathlib.Path(out)
    problems = []
    manifest_path = out / "manifest.json"
    if not manifest_path.is_file():
        return ["缺少 manifest.json"]
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("format") != "hsk-v2-staging" or manifest.get("version") != 2:
        problems.append("manifest.json format/version 不符")
    listed = {item["path"]: item for item in manifest.get("files", [])}
    actual = {p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file()}
    actual.discard("manifest.json")
    for rel in sorted(actual - set(listed)):
        problems.append(f"清单未列出文件 {rel}")
    for rel in sorted(set(listed) - actual):
        problems.append(f"清单列出的文件缺失 {rel}")
    if len(listed) != len(manifest['files']):
        problems.append('发布清单路径重复')
    for rel in sorted(set(listed) & actual):
        path = out / rel
        if not path.resolve().is_relative_to(out.resolve()):
            problems.append(f'非本目录文件 {rel}')
            continue
        data = path.read_bytes()
        if len(data) != listed[rel]["size"]:
            problems.append(f"{rel} 大小与清单不符")
        if sha256(data) != listed[rel]["sha256"]:
            problems.append(f"{rel} SHA-256 与清单不符")
    if manifest.get('index') != 'index.json' or 'index.json' not in actual:
        return problems + ['缺少或未指定 index.json']
    if any(not (out/rel).resolve().is_relative_to(out.resolve()) for rel in actual):
        return problems + ['暂存目录不允许指向外部文件']
    index = json.loads((out / manifest["index"]).read_text(encoding="utf-8"))
    if len({r['id'] for r in index['roles']}) != len(index['roles']):
        problems.append('角色编号重复')
    for role in index['roles']:
        if len({b['book'] for b in role['books']}) != len(role['books']):
            problems.append('书册编号重复')
        base = f"roles/{role['id']}"
        for obj, expected in [(role['gallery'],base+'/gallery.bin')]+[(b,base+f"/books/{b['book']}.book") for b in role['books']]:
            if obj['path']!=expected or expected not in actual or expected not in listed:
                return problems + [f'资源归属或路径错误 {expected}']
            if any(obj[k]!=listed[expected][k] for k in ('size','sha256')):
                problems.append(f'索引元数据不符 {expected}')
    if index.get("format") != "hsk-v2-index" or index.get("version") != 2:
        problems.append("index.json format/version 不符")
    galleries = {}
    for role in index.get("roles", []):
        gpath = out / role["gallery"]["path"]
        if not gpath.is_file():
            problems.append(f"缺少图库 {role['gallery']['path']}")
            continue
        try:
            gallery = v2fmt.parse_rga2(gpath.read_bytes(), expect_role=role["id"])
        except v2fmt.FormatError as exc:
            problems.append(f"{role['gallery']['path']} 校验失败 {exc.code}: {exc.detail}")
            continue
        galleries[role["id"]] = gallery
        if layout is not None:
            try:
                v2fmt.check_gallery_budget(gallery, layout["budgets"])
            except v2fmt.FormatError as exc:
                problems.append(f"{role['id']} 图库预算失败 {exc.code}: {exc.detail}")
        for item in role["books"]:
            bpath = out / item["path"]
            if not bpath.is_file():
                problems.append(f"缺少书册包 {item['path']}")
                continue
            try:
                pkg = v2fmt.parse_bkp2(bpath.read_bytes(), expect_book=item["book"])
            except v2fmt.FormatError as exc:
                problems.append(f"{item['path']} 校验失败 {exc.code}: {exc.detail}")
                continue
            if pkg["voiced"] != item["audio"]:
                problems.append(f"{item['path']} 有声标记与 index.json 不符")
            if pkg["card_count"] != item["cards"]:
                problems.append(f"{item['path']} cards 与 index.json 不符")
            if len(pkg["text_block"]) != item["textBytes"]:
                problems.append(f"{item['path']} textBytes 与 index.json 不符")
            if pkg["audio_len"] != item["audioBytes"]:
                problems.append(f"{item['path']} audioBytes 与 index.json 不符")
            if pkg["content_version"] != item["contentVersion"]:
                problems.append(f"{item['path']} contentVersion 与 index.json 不符")
            try:
                v2fmt.check_images_present(pkg["records"], galleries[role["id"]])
            except v2fmt.FormatError as exc:
                problems.append(f"{item['path']} 缺图 {exc.code}: {exc.detail}")
    for item in index.get("firmware", []):
        path = out / item["path"]
        if not path.is_file():
            problems.append(f"缺少固件 {item['path']}")
            continue
        data = path.read_bytes()
        if sha256(data) != item["sha256"] or len(data) != item["size"]:
            problems.append(f"{item['path']} 与 index.json 不符")
    return problems


def main(argv=None):
    ap = argparse.ArgumentParser(description="生成 V2 暂存发布物")
    ap.add_argument("--out", default=str(STAGING))
    ap.add_argument("--repo", default=str(REPO))
    ap.add_argument("--role", action="append")
    ap.add_argument("--content-version", type=int,
                    default=v2convert.DEFAULT_CONTENT_VERSION)
    ap.add_argument("--app", default=None, help="V2 应用镜像路径（缺省不写 app.bin）")
    ap.add_argument("--verify-only", action="store_true")
    args = ap.parse_args(argv)

    layout = layout_v2.load()
    layout_v2.validate(layout)
    if not args.verify_only:
        art = stage(args.out, args.repo, args.role, args.content_version, args.app)
        print(f"已生成 {len(art['files'])} 个文件到 {args.out}")
    problems = verify_staging(args.out, layout=layout)
    for item in problems:
        print(f"问题：{item}")
    if problems:
        return 1
    print("暂存目录校验通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
