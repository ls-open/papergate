"""results/manifest.json 共享只读原语：安全解析 + stale 判定 + 表反查。

单一来源（ARCHITECTURE.md §三）：results/manifest.json 的**解析**只有 load_manifest
一处，凡需要读 manifest 的调用侧一律走它，调用侧只决定"读不到（None）时怎么告警"
（缺失 / 损坏的降级口径按各自职责给出，如"有脚本无 manifest"、"该产出未登记"）。
各调用侧自写 json.loads 会让同一次损坏降级成不同结论（None / warning / 静默空）——
那是真实的漂移源。过期判定与 manifest 表反查同样共用本模块实现。

只读、纯函数、无 ctx 依赖（首参为 results_dir / project_root 路径），无项目内依赖：
  - load_manifest / load_table_map   安全解析（缺失/损坏 → None / {}）
  - tables_for_output                论文表号反查（table_map 值按 basename 匹配）
  - stale_deps_for                   单条 analysis 条目过期判定（status / record 共用）
快照豁免由调用侧控制（只对 kind=analysis 条目调用 stale_deps_for）。
"""
import json
import time
from pathlib import Path


_MTIME_TOLERANCE = 1e-6


def file_digest(path, chunk: int = 1 << 20) -> str:
    """文件内容 sha256（分块读，作为变更指纹的权威判定）。

    相对 mtime+size：git checkout/restore/切换分支会触碰文件 mtime 而不改内容，
    纯 mtime 指纹会误报"变更"；内容 hash 只随实际内容变化。调用方应先用
    stat（size+mtime）快速短路，仅疑似变更时再读全文 hash，避免对大文件
    （如冻结的 data/ 采集 CSV）反复读盘。与 pipe_meta.py 内嵌 _file_digest 对齐。
    """
    import hashlib
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            block = f.read(chunk)
            if not block:
                break
            h.update(block)
    return h.hexdigest()


def stat_sig(path: Path) -> dict:
    """依赖指纹：mtime + size + 内容 sha256（与 template/scripts/pipe_meta.py 同构）。"""
    st = path.stat()
    return {"mtime": st.st_mtime, "size": st.st_size, "hash": file_digest(path)}


def realign_entry(entry: dict, project_root: Path, rel_out: str) -> None:
    """留档：把条目的脚本依赖与 generated_at 对齐到当前状态。

    `record` 与 `pipe_meta.finalize_manifest` 是 manifest 的两个写者；字段结构
    必须同构，否则 `stale_deps_for` 会在两边读到不同的形状。这里集中「对齐」
    这一个写动作，CLI 不再自己拼 deps。

    语义是「确认本产物与当前脚本一致」，不是静音：脚本之后再改，过期检测照常
    告警。generated_at 只能由产出方决定，故取产物自身 mtime 而非确认时刻。
    """
    if not isinstance(entry.get("deps"), dict):
        entry["deps"] = {}
    script = entry.get("script")
    if script:
        script_path = project_root / script
        if script_path.exists():
            entry["deps"][script] = stat_sig(script_path)
    try:
        out_mtime = (project_root / rel_out).stat().st_mtime
        entry["generated_at"] = time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(out_mtime))
    except OSError:
        pass
    # 废止的旧标记：曾用于「永久豁免」，确认只应对齐指纹，不该静音后续变更。
    for legacy in ("frozen", "frozen_at", "recorded", "recorded_at"):
        entry.pop(legacy, None)

def load_manifest(results_dir: Path) -> dict | None:
    """读取 results/manifest.json；缺失、非法 JSON 或顶层非对象一律返回 None。

    本函数只回答"能不能读出 manifest 字典"，**不替调用方决定结论**：文件缺失与
    内容损坏同归 None，需要区分的调用侧自行 `(results_dir / "manifest.json").exists()`
    （如 status 就是这么分成"未接管线"与"文件损坏"两条展示口径的）。
    """
    path = results_dir / "manifest.json"
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def load_table_map(results_dir: Path) -> dict[str, list[str] | None]:
    """读取 results/table_map.json（论文表号 → 数据源文件名），缺失/损坏返回 {}。

    归一化：单值字符串 → 单元素列表；显式 null / "none" / 空数组 → None
    （表示「声明了无数据源」，概念表等），与「键不存在」（未声明）区分。
    """
    path = results_dir / "table_map.json"
    if not path.exists():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(raw, dict):
        return {}
    result: dict[str, list[str] | None] = {}
    for k, v in raw.items():
        if v is None or v == "none":
            result[str(k)] = None
        elif isinstance(v, str):
            result[str(k)] = [v.strip()] if v.strip() else None
        elif isinstance(v, (list, tuple)):
            files = [f.strip() for f in v if isinstance(f, str) and f.strip()]
            result[str(k)] = files or None
    return result


def tables_for_output(table_map: dict, rel_out: str) -> list:
    """反查引用某产出的论文表号。

    table_map 键为论文表号，值为纯文件名（可 str / list[str] / null），manifest 的
    output 键带目录前缀（results/...、processed/...）→ 按 basename 匹配。无引用返回 []。
    """
    base = Path(rel_out).name
    return sorted(
        table_no for table_no, sources in table_map.items()
        if _sources_contain(sources, base)
    )


def _sources_contain(sources: list[str] | None, base: str) -> bool:
    return any(Path(s).name == base for s in sources or [])


def stale_deps_for(project_root: Path, entry: dict) -> list:
    """判定单条 analysis 条目是否过期：任一 deps 在登记后变更 → 返回其相对路径列表。

    判定口径（status 的结果时效与 record 留档共用）：
      - dep 缺失 → f"{rel}（已删除）"；stat 失败 → f"{rel}（无法读取）"
      - size+mtime 均相符（容差 1e-6）→ 未变（不读内容，大文件零成本）
      - 疑似变更：登记含 hash → file_digest 内容 sha256 权威裁决（区分内容真变与
        仅 git checkout/换分支触碰 mtime）；旧格式无 hash → 维持 mtime+size 语义判过期
    调用侧负责只对 kind=analysis 条目调用（快照豁免），返回值保持脚本原语义。
    """
    stale = []
    for rel_dep, sig_raw in (entry.get("deps") or {}).items():
        sig = sig_raw if isinstance(sig_raw, dict) else {}
        dep_path = project_root / rel_dep
        if not dep_path.exists():
            stale.append(f"{rel_dep}（已删除）")
            continue
        try:
            st = dep_path.stat()
        except OSError:
            stale.append(f"{rel_dep}（无法读取）")
            continue
        if st.st_size == sig.get("size") and abs(st.st_mtime - sig.get("mtime", 0)) <= _MTIME_TOLERANCE:
            continue
        sig_hash = sig.get("hash")
        if sig_hash:
            if file_digest(dep_path) != sig_hash:
                stale.append(rel_dep)
        else:
            stale.append(rel_dep)
    return stale
