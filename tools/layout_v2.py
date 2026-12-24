"""HSK Storybook V2 Flash 布局的唯一来源。

加载 layout/v2_layout.json，做硬约束校验，并生成或校验：
  * ESP-IDF 分区表 CSV（partitions_v2.csv）
  * Web 端使用的布局 JSON
  * 固件使用的 C 头文件宏

任何工具、构建脚本、网页和测试都必须通过本模块获取布局，不得各自硬编码地址。
"""

import argparse
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
SOURCE = ROOT / "layout" / "v2_layout.json"
V1_CSV = ROOT / "firmware" / "partitions.csv"
V2_CSV = ROOT / "firmware" / "partitions_v2.csv"
WEB_JSON = ROOT / "web" / "generated" / "layout_v2.json"
FW_HEADER = ROOT / "firmware" / "main" / "layout_v2_generated.h"

ERASE = 0x1000
APP_ALIGN = 0x10000
FLASH = 0x800000
HEAD_END = 0x10000
CARDID = {"label": "cardid", "type": 0x01, "subtype": 0x02, "start": 0x356000, "size": 0x4000}
CUSTOM_ROLES = {"gallery", "profile", "books"}


class LayoutError(Exception):
    pass


def _int(value):
    return int(value, 16) if isinstance(value, str) else int(value)


def load(path=SOURCE):
    raw = json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    parts = []
    for p in raw["partitions"]:
        parts.append({
            "label": p["label"],
            "type": _int(p["type"]),
            "subtype": _int(p["subtype"]),
            "start": _int(p["start"]),
            "size": _int(p["size"]),
            "role": p["role"],
            "protect": p["protect"],
        })
    parts.sort(key=lambda p: p["start"])
    flash = raw["flash"]
    budgets = {k: _int(v) for k, v in raw["budgets"].items() if k != "max_books_per_install"}
    budgets["max_books_per_install"] = raw["budgets"]["max_books_per_install"]
    return {
        "name": raw["name"],
        "version": raw["version"],
        "flash_size": _int(flash["size"]),
        "erase_block": _int(flash["erase_block"]),
        "app_alignment": _int(flash["app_alignment"]),
        "head_end": _int(flash["head_reserved"]["end"]),
        "partitions": parts,
        "budgets": budgets,
        "subtype_policy": raw["subtype_policy"],
        "books_policy": raw["books_policy"],
        "device_art": raw["device_art"],
    }


def by_label(layout, label):
    for p in layout["partitions"]:
        if p["label"] == label:
            return p
    raise LayoutError(f"缺少分区 {label}")


def validate(layout, *, version=2):
    errors = []
    if version not in (2, 3) or layout['version'] != version:
        raise LayoutError('分区布局版本不匹配')
    parts = layout["partitions"]
    if layout["flash_size"] != FLASH:
        errors.append(f"Flash 容量应为 0x{FLASH:x}")
    if layout["erase_block"] != ERASE or layout["app_alignment"] != APP_ALIGN:
        errors.append("擦除块或应用对齐参数异常")
    if layout["head_end"] != HEAD_END:
        errors.append("前 64 KiB 预算边界异常")

    labels = [p["label"] for p in parts]
    if len(set(labels)) != len(labels):
        errors.append("分区标签重复")

    for p in parts:
        if p["size"] <= 0:
            errors.append(f"{p['label']} 长度为 0")
        if p["start"] % ERASE or p["size"] % ERASE:
            errors.append(f"{p['label']} 未按 4 KiB 对齐")
        if p["start"] + p["size"] > layout["flash_size"]:
            errors.append(f"{p['label']} 越出 Flash 末端")
        if p["type"] == 0x00 and p["start"] % APP_ALIGN:
            errors.append(f"{p['label']} 应用分区未按 64 KiB 对齐")
        if p["role"] == "system" and p["start"] + p["size"] > layout["head_end"]:
            errors.append(f"{p['label']} 越出前 64 KiB 预算")
        if p["role"] != "system" and p["start"] < layout["head_end"]:
            errors.append(f"{p['label']} 侵入引导与系统区")
        if p["role"] in CUSTOM_ROLES:
            reserved = {_int(x) for x in layout["subtype_policy"]["reserved_by_idf"]}
            vendor = {_int(x) for x in layout["subtype_policy"]["observed_vendor"]}
            if p["subtype"] in reserved or p["subtype"] in vendor:
                errors.append(f"{p['label']} 子类型 0x{p['subtype']:02x} 与保留或原厂值冲突")
        if p["role"] in {"records", "identity"} and p["subtype"] != 0x02:
            errors.append(f"{p['label']} 必须使用 NVS 子类型 0x02")

    for a, b in zip(parts, parts[1:]):
        if a["start"] + a["size"] > b["start"]:
            errors.append(f"{a['label']} 与 {b['label']} 重叠")
        elif a["role"] != "system" and b["role"] != "system" and a["start"] + a["size"] != b["start"]:
            errors.append(f"{a['label']} 与 {b['label']} 之间存在未分配空洞")

    cardid = by_label(layout, "cardid")
    expected = CARDID if version == 2 else {**CARDID, 'start': 0x260000}
    if cardid['protect'] != 'readonly' or cardid['role'] != 'identity':
        errors.append('cardid 必须是只读身份区')
    for key, want in expected.items():
        if cardid[key] != want:
            errors.append(f"cardid 的 {key} 必须为 {want!r}")

    if version == 3:
        books = by_label(layout, 'books')
        if labels != ['nvs','phy_init','factory','role_art','profile','study','cardid','books']:
            errors.append('单区布局不允许额外分区或分区错位')
        if (books['type'], books['subtype'], books['role'], books['protect']) != (1, 0x53, 'books', 'writable'):
            errors.append('统一词书区属性错误')
        if books['start'] != cardid['start'] + cardid['size'] or books['start'] + books['size'] != FLASH:
            errors.append('统一词书区必须从身份区末端连续延伸到 Flash 末端')
        books_size = books['size']
    else:
        books_a, books_b = by_label(layout, 'books_a'), by_label(layout, 'books_b')
        if books_a['start'] + books_a['size'] != cardid['start']:
            errors.append('books_a 末端必须正好接 cardid 起点')
        if books_b['start'] != cardid['start'] + cardid['size']:
            errors.append('books_b 起点必须紧接 cardid 末端')
        books_size = books_a['size'] + books_b['size']

    b = layout["budgets"]
    checks = [
        ("app_max", by_label(layout, "factory")["size"]),
        ("role_art_total", by_label(layout, "role_art")["size"]),
        ("profile_total", by_label(layout, "profile")["size"]),
        ("study_total", by_label(layout, "study")["size"]),
        ("books_total", books_size),
    ]
    for key, want in checks:
        if b[key] != want:
            errors.append(f"预算 {key} 与分区实际长度不一致")
    if b["role_art_static"] + b["role_art_dynamic"] != b["role_art_total"]:
        errors.append("role_art 静态与动态预算之和必须等于总上限")
    if b["profile_cover_image"] != 240 * 320 * 2:
        errors.append("封面图必须为 240×320 RGB565 即 153600 字节")
    if b["profile_cover_image"] > b["profile_total"]:
        errors.append("封面图超出 profile 分区")
    if b["install_hard_cap"] + b["install_reserve_min"] > b["books_total"]:
        errors.append("安装硬上限加保留空间超出词书区")
    if b["max_books_per_install"] != 4:
        errors.append("单次安装上限必须为 4 册")

    art = layout["device_art"]
    if art["compat_image"]["bytes"] != art["compat_image"]["width"] * art["compat_image"]["height"] * 2:
        errors.append("兼容图字节数与尺寸不符")
    if art["future_illustration"]["bytes"] != art["future_illustration"]["width"] * art["future_illustration"]["height"] * 2:
        errors.append("未来插画字节数与尺寸不符")
    if art["future_illustration"]["bytes"] * 12 > b["role_art_static"]:
        errors.append("12 张未来插画超出静态图预算")

    if errors:
        raise LayoutError("；".join(errors))
    return True


def render_csv(layout):
    lines = ["# Name, Type, SubType, Offset, Size, Flags",
             f"# 由 tools/layout_v2.py 从 layout/v{layout['version']}_layout.json 生成，请勿手工修改"]
    for p in layout["partitions"]:
        lines.append(f"{p['label']}, {p['type']:#04x}, {p['subtype']:#04x}, {p['start']:#08x}, {p['size']:#08x},")
    return "\n".join(lines) + "\n"


def render_web(layout):
    payload = {
        "name": layout["name"],
        "version": layout["version"],
        "flashSize": layout["flash_size"],
        "eraseBlock": layout["erase_block"],
        "appAlignment": layout["app_alignment"],
        "partitions": [{
            "label": p["label"], "type": p["type"], "subtype": p["subtype"],
            "start": p["start"], "size": p["size"], "role": p["role"], "protect": p["protect"],
        } for p in layout["partitions"]],
        "budgets": layout["budgets"],
        "deviceArt": layout["device_art"],
    }
    return json.dumps(payload, ensure_ascii=False, indent=2) + "\n"


def render_header(layout):
    lines = ["/* 由 tools/layout_v2.py 生成，请勿手工修改 */",
             "#ifndef LAYOUT_V2_GENERATED_H", "#define LAYOUT_V2_GENERATED_H", "",
             f"#define V2_FLASH_SIZE 0x{layout['flash_size']:x}",
             f"#define V2_ERASE_BLOCK 0x{layout['erase_block']:x}",
             f"#define V2_APP_MAX 0x{layout['budgets']['app_max']:x}",
             f"#define V2_ROLE_ART_TOTAL 0x{layout['budgets']['role_art_total']:x}",
             f"#define V2_ROLE_ART_STATIC 0x{layout['budgets']['role_art_static']:x}",
             f"#define V2_PROFILE_TOTAL 0x{layout['budgets']['profile_total']:x}",
             f"#define V2_STUDY_TOTAL 0x{layout['budgets']['study_total']:x}",
             f"#define V2_BOOKS_TOTAL 0x{layout['budgets']['books_total']:x}",
             f"#define V2_INSTALL_HARD_CAP 0x{layout['budgets']['install_hard_cap']:x}",
             f"#define V2_INSTALL_RESERVE_MIN 0x{layout['budgets']['install_reserve_min']:x}",
             f"#define V2_MAX_BOOKS_PER_INSTALL {layout['budgets']['max_books_per_install']}", ""]
    for p in layout["partitions"]:
        macro = "V2_PART_" + p["label"].upper()
        lines.append(f"#define {macro}_START 0x{p['start']:x}")
        lines.append(f"#define {macro}_SIZE 0x{p['size']:x}")
    lines += ["", "#endif", ""]
    return "\n".join(lines).replace('V2_', f"V{layout['version']}_")


TARGETS = {"csv": (V2_CSV, render_csv), "web": (WEB_JSON, render_web), "header": (FW_HEADER, render_header)}


def targets(layout):
    if layout['version'] == 3:
        return {'csv': (V2_CSV.with_name('partitions_v3.csv'), render_csv),
                'web': (WEB_JSON.with_name('layout_v3.json'), render_web),
                'header': (FW_HEADER.with_name('layout_v3_generated.h'), render_header)}
    return TARGETS


def write_all(layout, only=None):
    written = []
    for key, (path, render) in targets(layout).items():
        if only and key not in only:
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(render(layout), encoding="utf-8", newline="\n")
        written.append(path)
    return written


def check_all(layout, only=None):
    problems = []
    for key, (path, render) in targets(layout).items():
        if only and key not in only:
            continue
        if not path.exists():
            problems.append(f"缺少生成物 {path}")
        elif path.read_text(encoding="utf-8") != render(layout):
            problems.append(f"{path} 与布局源不一致")
    return problems


def main(argv=None):
    ap = argparse.ArgumentParser(description="Flash 布局校验与生成")
    ap.add_argument('--version', type=int, choices=(2, 3), default=2, help='2 为现有双区，3 为新版单区')
    ap.add_argument("--check", action="store_true", help="校验布局源并检查生成物是否一致")
    ap.add_argument("--write", action="store_true", help="写入生成物")
    ap.add_argument("--only", choices=sorted(TARGETS), action="append", help="只处理指定目标")
    ap.add_argument("--print", dest="show", action="store_true", help="打印校验后的布局摘要")
    args = ap.parse_args(argv)

    layout = load(SOURCE.with_name(f'v{args.version}_layout.json'))
    try:
        validate(layout, version=args.version)
    except LayoutError as exc:
        print(f"布局校验失败：{exc}", file=sys.stderr)
        return 2

    if args.show or not (args.check or args.write):
        for p in layout["partitions"]:
            print(f"{p['label']:9s} type=0x{p['type']:02x} sub=0x{p['subtype']:02x} "
                  f"start=0x{p['start']:06x} size=0x{p['size']:06x} end=0x{p['start'] + p['size']:06x} {p['role']}")
        b = layout["budgets"]
        print(f"词书区 {b['books_total']} B，安装硬上限 {b['install_hard_cap']} B，保留 {b['install_reserve_min']} B，"
              f"最多 {b['max_books_per_install']} 册")

    if args.write:
        for path in write_all(layout, args.only):
            print(f"已写入 {path}")
    if args.check:
        problems = check_all(layout, args.only)
        for item in problems:
            print(item, file=sys.stderr)
        if problems:
            return 3
        print("生成物与布局源一致")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
