"""Write a human-readable inventory of the layout actually used by the simulator.

The report quotes this file so machine ids, berth coordinates and corridor
directions cannot drift from layout_three_lines.txt.
"""

import argparse
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent
STAGES = ("制绒", "扩散", "刻蚀", "PECVD", "丝网印刷")


def parse_layout(path):
    machines, parking, endpoints = [], [], {}
    corridors = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.split("#")[0].strip()
        if not line:
            continue
        parts = line.split()
        if parts[0] in ("ROW", "COL"):
            corridors.append(parts)
        elif parts[0] == "MACHINE":
            values = parts[1:]
            machines.append(dict(stage=int(values[0]), ix=int(values[1]), iy=int(values[2]),
                                 ox=int(values[3]), oy=int(values[4]), seconds=float(values[5]),
                                 capacity=int(values[6]), line=int(values[7]),
                                 trays=int(values[8]) if len(values) > 8 else 2))
        elif parts[0] in ("RAW", "FINISHED", "PARK"):
            node = (int(parts[1]), int(parts[2]))
            if parts[0] == "PARK":
                parking.append(node)
            else:
                endpoints[parts[0]] = node
    return machines, parking, endpoints, corridors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--layout", type=Path, default=ROOT / "layout_three_lines.txt")
    parser.add_argument("--output", type=Path, default=ROOT / "三产线地图说明.md")
    parser.add_argument("--binary", type=Path,
                        default=ROOT / "build" / "pv_agv.exe")
    args = parser.parse_args()

    machines, parking, endpoints, corridors = parse_layout(args.layout)
    check = subprocess.run([str(args.binary), str(args.layout), "check"],
                           capture_output=True, text=True)
    lines = [
        "# 三产线光伏车间地图说明",
        "",
        f"地图文件：`{args.layout.name}`（由 `generate_three_line_map.py` 生成，"
        "本文件由 `describe_layout.py` 依据同一文件导出）。",
        f"渲染图：`三产线地图.png`（坐标轴为米，箭头为通行方向，编号为“产线-工序-机台”）。",
        "",
        "## 1. 地图规模",
        "",
        f"- 机台总数：{len(machines)}（3 条产线 × 5 道工序 × 3 台并行机）",
        f"- 停车位：{len(parking)} 个独立 `PARK` 节点，位于 y=3 与 y=29 两条停放支路",
        f"- 原料仓：{endpoints.get('RAW')}，成品仓：{endpoints.get('FINISHED')}",
        "- 单向通道：ROW 4（东）、ROW 12（东）、ROW 20（西）、ROW 28（西）、"
        "COL 0（北）、COL 34（南）",
        "- 双向单车宽通道：COL 1、COL 17、COL 33 三段纵向连接通道，"
        "相邻节点间双向共用同一物理路段",
        "",
        "## 2. 通道方向定义",
        "",
        "| 类型 | 行/列 | 位置 | 方向 | 相邻节点方向数 |",
        "|---|---|---|---|---|",
    ]
    for kind, fixed, first, last, direction in corridors:
        lines.append(f"| {kind} | {fixed} | {first}..{last} | {direction} | "
                     f"{'双向' if direction == 'BOTH' else '单向'} |")
    lines += [
        "",
        "机台接驳口与停车位均通过长度为 1 米的支路（`SPUR`）接入主通道，"
        "该支路对出入双向开放但容量为 1 台车。",
        "",
        "## 3. 机台清单（含坐标）",
        "",
        "机台编号 `产线-工序-机台`，坐标单位为米。",
        "",
        "| 编号 | 工序 | 加工时间/s | 投料口 (x,y) | 取料口 (x,y) | 出口容量/篮 | 初始叠片盒（仅制绒生效） |",
        "|---|---|---|---|---|---|---|",
    ]
    for machine in machines:
        machine_id = f"{machine['line'] + 1}-{machine['stage'] + 1}-" \
                     f"{1 + sum(1 for m in machines if m['line'] == machine['line'] and m['stage'] == machine['stage'] and machines.index(m) < machines.index(machine))}"
        lines.append(f"| {machine_id} | {STAGES[machine['stage']]} | {machine['seconds']:.0f} | "
                     f"({machine['ix']}, {machine['iy']}) | ({machine['ox']}, {machine['oy']}) | "
                     f"{machine['capacity']} | {machine['trays']} |")
    lines += [
        "",
        "## 4. 停车位坐标",
        "",
        "| 序号 | (x, y) | 序号 | (x, y) | 序号 | (x, y) | 序号 | (x, y) |",
        "|---|---|---|---|---|---|---|---|",
    ]
    quarter = (len(parking) + 3) // 4
    columns = [parking[i * quarter:(i + 1) * quarter] for i in range(4)]
    for row in range(quarter):
        cells = []
        for column in columns:
            if row < len(column):
                cells += [str(row + 1), str(column[row])]
            else:
                cells += ["", ""]
        lines.append("| " + " | ".join(cells) + " |")
    lines += [
        "",
        "## 5. 由仿真程序给出的自检结果",
        "",
        "命令：`pv_agv layout_three_lines.txt check`（与仿真共用同一解析器）。",
        "",
        "```text",
        check.stdout.strip(),
        "```",
        "",
        "判读要点：`parking_not_private 0` 与 `machine_berth_not_private 0` 说明每个停车位"
        "和每个机台接驳口都是独立支路；`two_way_shared_capacity` 等于 `two_way_segments`"
        "且 `counterexamples 0` 说明双向单车宽通道两个方向共用同一物理路段容量；"
        "`unreachable_forward 0`、`unreachable_backward 0`、`weak_components 1` 说明"
        "所有机台、停车位与仓库两两可达，跨产线指派在路网层面成立。",
        "",
    ]
    args.output.write_text("\n".join(lines), encoding="utf-8")
    print(f"written {args.output}")


if __name__ == "__main__":
    main()
