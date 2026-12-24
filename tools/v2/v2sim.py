# -*- coding: utf-8 -*-
"""V2 容量模拟。

先缓存每册尺寸（只读扫描 VPK1），再穷举同角色 1 至 4 册的全部组合，
用与 v2plan 完全一致的放置与计费口径做真实布局模拟，不生成实体文件。
结果写入 project/reports/。
"""
from __future__ import annotations

import argparse
import itertools
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

import layout_v2  # noqa: E402
from v2 import v2convert, v2fmt, v2plan  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parents[2]
REPO = ROOT / "repository"
REPORTS = ROOT / "reports"


def cache_role(role_id, repo=REPO):
    """缓存一个角色的每册尺寸与图片去重键。"""
    packs = sorted((pathlib.Path(repo) / "roles" / role_id / "packs").glob("*.vpk"))
    portraits = v2convert.portraits(repo, role_id)
    scans = {}
    for path in packs:
        scan = v2convert.scan_book(path.read_bytes())
        if portraits:
            scan['image_keys'] = [p['image_id'] for p in portraits]
            scan['image_bytes'] = len(portraits[0]['data'])
        scans[scan["book_id"]] = scan
    return scans


def simulate_role(role_id, scans, layout, max_books=4):
    bounds = v2fmt.books_bounds_from_layout(layout)
    budgets = layout["budgets"]
    book_ids = sorted(scans)
    specs = {bid: v2plan.spec_from_scan(scans[bid], role_id) for bid in book_ids}
    key_sets = {bid: frozenset(k for k in scans[bid]["image_keys"] if k is not None)
                for bid in book_ids}

    image_bytes = next(iter(scans.values()), {}).get('image_bytes', v2convert.COMPAT_BYTES)
    counts = {}
    failures = {}
    worst = None
    per_k = {}
    for k in range(1, max_books + 1):
        total = 0
        ok_count = 0
        for combo in itertools.combinations(book_ids, k):
            total += 1
            chosen = [specs[b] for b in combo]
            res = v2plan.simulate(chosen, bounds, budgets)
            union = set()
            for b in combo:
                union |= key_sets[b]
            gallery = v2convert.gallery_layout(len(union), image_bytes)
            gallery_ok = (gallery["static_bytes"] <= budgets["role_art_static"]
                          and gallery["total_bytes"] <= budgets["role_art_total"])
            if res["ok"] and gallery_ok:
                ok_count += 1
            else:
                reason = res["reason"] or (v2plan.P_GALLERY_BUDGET if not gallery_ok else None)
                failures[reason] = failures.get(reason, 0) + 1
            counts[k] = counts.get(k, 0) + 1
            if k == max_books:
                key = (res["books_bytes"], combo)
                if worst is None or key > (worst["books_bytes"], tuple(worst["books"])):
                    worst = {"books": list(combo), "books_bytes": res["books_bytes"],
                             "remaining_bytes": budgets["books_total"] - res["books_bytes"],
                             "fragment_bytes": res["fragment_bytes"],
                             "blocks_bytes": res["blocks_bytes"],
                             "books_a_used": res["books_a_used"],
                             "books_b_used": res["books_b_used"],
                             "ok": res["ok"], "reason": res["reason"],
                             "gallery_images": len(union),
                             "gallery_bytes": gallery["total_bytes"]}
        per_k[k] = {"combinations": total, "ok": ok_count, "rejected": total - ok_count}

    voiced = sum(1 for b in book_ids if scans[b]["voiced"])
    raw_bytes = sum(scans[b]["vpk_size"] for b in book_ids)
    package_bytes = sum(v2fmt.table_size_for(scans[b]["card_count"])
                        + scans[b]["text_len"] + scans[b]["audio_bytes"]
                        for b in book_ids)
    all_keys = set()
    for bid in book_ids:
        all_keys |= key_sets[bid]
    gallery_all = v2convert.gallery_layout(len(all_keys), image_bytes)
    return {
        "role": role_id,
        "books": len(book_ids),
        "voiced_books": voiced,
        "silent_books": len(book_ids) - voiced,
        "raw_vpk_bytes": raw_bytes,
        "book_package_bytes": package_bytes,
        "raw_image_slots": sum(scans[b]["image_slots"] for b in book_ids),
        "unique_images": len(all_keys),
        "dedup_saved_images": sum(scans[b]["image_slots"] for b in book_ids) - len(all_keys),
        "gallery_static_bytes": gallery_all["static_bytes"],
        "gallery_total_bytes": gallery_all["total_bytes"],
        "gallery_overhead_bytes": gallery_all["overhead_bytes"],
        "packed_bytes": package_bytes + gallery_all["total_bytes"],
        "reserve_min_bytes": budgets["install_reserve_min"],
        "hard_cap_bytes": budgets["install_hard_cap"],
        "books_total_bytes": budgets["books_total"],
        "books_a_size": bounds[v2fmt.PART_BOOKS_A],
        "books_b_size": bounds[v2fmt.PART_BOOKS_B],
        "combinations": counts,
        "per_k": per_k,
        "worst_four": worst,
        "failure_reasons": failures,
        "per_book": [{
            "book": bid, "level": scans[bid]["level"],
            "cards": scans[bid]["card_count"], "voiced": scans[bid]["voiced"],
            "text_bytes": scans[bid]["text_len"],
            "audio_bytes": scans[bid]["audio_bytes"],
            "vpk_bytes": scans[bid]["vpk_size"],
            "install_bytes": v2plan.book_cost(specs[bid]),
        } for bid in book_ids],
    }


def run(repo=REPO, roles=None):
    layout = layout_v2.load()
    layout_v2.validate(layout)
    ids = roles or v2convert.RELEASE_ROLES
    out = []
    for rid in sorted(ids):
        scans = cache_role(rid, repo)
        out.append(simulate_role(rid, scans, layout))
    return {"format": "hsk-v2-sim-report", "version": 2,
            "layout": {"books_total": layout["budgets"]["books_total"],
                       "install_hard_cap": layout["budgets"]["install_hard_cap"],
                       "install_reserve_min": layout["budgets"]["install_reserve_min"],
                       "role_art_total": layout["budgets"]["role_art_total"],
                       "role_art_static": layout["budgets"]["role_art_static"]},
            "roles": out}


def main(argv=None):
    ap = argparse.ArgumentParser(description="V2 容量模拟")
    ap.add_argument("--repo", default=str(REPO))
    ap.add_argument("--role", action="append")
    ap.add_argument("--out", default=str(REPORTS / "v2sim_report.json"))
    args = ap.parse_args(argv)

    report = run(args.repo, args.role)
    out = pathlib.Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(out.suffix + ".tmp")
    tmp.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                   encoding="utf-8", newline="\n")
    tmp.replace(out)
    for role in report["roles"]:
        w = role["worst_four"]
        print(f"{role['role']:8s} 册 {role['books']} 有声 {role['voiced_books']} "
              f"无声 {role['silent_books']} 原始 {role['raw_vpk_bytes']} B "
              f"图 {role['raw_image_slots']}->{role['unique_images']} "
              f"打包 {role['packed_bytes']} B")
        print(f"         组合 {role['combinations']} 最差四册 {w['books']} "
              f"占用 {w['books_bytes']} B 剩余 {w['remaining_bytes']} B "
              f"碎片 {w['fragment_bytes']} B 判定 {'通过' if w['ok'] else w['reason']}")
        if role["failure_reasons"]:
            print(f"         失败原因 {role['failure_reasons']}")
    print(f"报告已写入 {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
