# -*- coding: utf-8 -*-
"""清空数据库中的演示课程，并导入四门真实课程及其课件资料。"""
import argparse
import json
import pathlib
import re
import shutil
import sqlite3
import subprocess
import time
import xml.etree.ElementTree as ET
import zipfile

A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
PDFTOTEXT = r"C:\Users\31531\.zcode\preinstalled-tools\production\bin\pdftotext.exe"

KP_JSON = pathlib.Path(__file__).with_name("course_knowledge_points.json")

COURSES = [
    {
        "id": "CPP101",
        "name": "C++程序设计",
        "description": "C++ 面向对象程序设计、类与对象、继承多态、模板、STL、异常处理和输入输出流",
        "credit": 3.0,
        "path": r"D:\大学\大一上\c++\课件",
    },
    {
        "id": "OS101",
        "name": "操作系统",
        "description": "进程、线程、并发、死锁、内存管理、单处理器调度、IO 管理和文件系统",
        "credit": 4.0,
        "path": r"D:\大学\大一上\操作系统\课件",
    },
    {
        "id": "CO101",
        "name": "计算机组成原理",
        "description": "数据表示、数值运算、存储系统、中央处理器和输入输出系统",
        "credit": 4.0,
        "path": r"D:\大学\大一上\计算机组成原理\课件",
    },
    {
        "id": "DS101",
        "name": "数据结构",
        "description": "线性表、栈和队列、串和数组、树和二叉树、图、查找与排序",
        "credit": 4.0,
        "path": r"D:\大学\大一上\数据结构\课件",
    },
]


def pptx_text(path: pathlib.Path) -> str:
    parts = []
    with zipfile.ZipFile(path) as z:
        slides = [n for n in z.namelist() if re.match(r"ppt/slides/slide\d+\.xml$", n)]
        slides.sort(key=lambda n: int(re.search(r"slide(\d+)\.xml", n).group(1)))
        for n in slides:
            root = ET.fromstring(z.read(n))
            paras = []
            for para in root.iter(A + "p"):
                txt = "".join(t.text or "" for t in para.iter(A + "t")).strip()
                if txt:
                    paras.append(txt)
            if paras:
                parts.append("\n".join(paras))
    return "\n\n".join(parts)


def pdf_text(path: pathlib.Path) -> str:
    r = subprocess.run([PDFTOTEXT, "-layout", "-enc", "UTF-8", str(path), "-"], capture_output=True)
    return r.stdout.decode("utf-8", "ignore")


def clean_text(text: str) -> str:
    text = text.replace("\x00", " ")
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def natural_key(path: pathlib.Path):
    m = re.search(r"(\d+)", path.stem)
    return (int(m.group(1)) if m else 999, path.name)


def chapter_title(course_id: str, stem: str) -> str:
    s = stem
    if course_id == "OS101":
        s = re.sub(r"^OS(\d+)[-_]\s*", r"第\1章 ", s)
    s = re.sub(r"-20\d{2}$", "", s)
    s = re.sub(r"-+$", "", s)
    return s.strip()


def kp_name(chapter: str) -> str:
    s = re.sub(r"^第\s*\d+\s*章\s*", "", chapter).strip(" -")
    return s or chapter


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=r"D:\软件工程课设\材料提交\第XX小组\项目发布\便携版\后端\app.db")
    ap.add_argument("--backup-dir", default=r"D:\软件工程课设\01_历史归档")
    ap.add_argument("--only", default="", help="只导入指定课程 ID，逗号分隔，如 CPP101,OS101,CO101")
    args = ap.parse_args()
    only_ids = {x.strip().upper() for x in args.only.split(",") if x.strip()}
    selected_courses = [c for c in COURSES if not only_ids or c["id"].upper() in only_ids]

    db_path = pathlib.Path(args.db)
    backup_dir = pathlib.Path(args.backup_dir)
    backup_dir.mkdir(parents=True, exist_ok=True)
    backup = backup_dir / f"app_before_course_import_{time.strftime('%Y%m%d_%H%M%S')}.db"
    shutil.copy2(db_path, backup)
    print("backup:", backup)

    # 预先解析四门课程资料
    parsed = []
    for c in selected_courses:
        folder = pathlib.Path(c["path"])
        files = sorted([f for f in folder.iterdir() if f.suffix.lower() in {".pptx", ".pdf"}], key=natural_key)
        items = []
        for f in files:
            if f.suffix.lower() == ".pptx":
                text = pptx_text(f)
            else:
                text = pdf_text(f)
            text = clean_text(text)
            if not text:
                text = f.stem
            items.append({"file": f, "title": f.stem, "text": text})
        parsed.append((c, items))
        print(c["name"], "files:", len(items), "chars:", sum(len(x["text"]) for x in items))

    kp_data = {}
    if KP_JSON.exists():
        kp_data = json.loads(KP_JSON.read_text(encoding="utf-8"))

    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA foreign_keys=OFF")
    cur = conn.cursor()

    cur.execute("SELECT id FROM user WHERE role='teacher' LIMIT 1")
    row = cur.fetchone()
    teacher_id = row[0] if row else "u_teacher"

    # 清理课程及关联学习数据，保留用户和 AI 配置
    for table in [
        "path_item", "learning_path", "learning_record", "feedback", "favorite",
        "audit_record", "chat_message", "ai_conversation", "resource_knowledge_point",
        "course_resource", "faq", "knowledge_point", "chapter", "course", "ai_call_log",
    ]:
        cur.execute(f"DELETE FROM {table}")

    for c, items in parsed:
        cur.execute(
            "INSERT INTO course (id, name, description, credit, prerequisite_id) VALUES (?, ?, ?, ?, NULL)",
            (c["id"], c["name"], c["description"], c["credit"]),
        )
        prefix = c["id"].lower()
        prev_kp = None
        kp_seq = 0
        for idx, item in enumerate(items, start=1):
            ch_title = chapter_title(c["id"], item["title"])
            ch_id = f"ch_{prefix}_{idx:02d}"
            r_id = f"r_{prefix}_{idx:02d}"
            cur.execute(
                "INSERT INTO chapter (id, course_id, title, order_no) VALUES (?, ?, ?, ?)",
                (ch_id, c["id"], ch_title, idx),
            )
            kp_items = kp_data.get(c["id"], {}).get(ch_id) or [
                {"name": kp_name(ch_title), "difficulty": min(4, 1 + (idx - 1) // 3)}
            ]
            f = item["file"]
            cur.execute(
                "INSERT INTO course_resource (id, chapter_id, course_id, teacher_id, title, category, scope, file_type, file_size, file_path, content, status, index_status, kb_version, created_at) "
                "VALUES (?, ?, ?, ?, ?, 'courseware', 'chapter', ?, ?, ?, ?, 'approved', 'indexed', 1, CURRENT_TIMESTAMP)",
                (r_id, ch_id, c["id"], teacher_id, item["title"], f.suffix.lower().lstrip("."), f.stat().st_size, str(f), item["text"]),
            )
            for j, kp in enumerate(kp_items, start=1):
                kp_id = f"kp_{prefix}_{idx:02d}" if j == 1 else f"kp_{prefix}_{idx:02d}_{j}"
                kp_seq += 1
                cur.execute(
                    "INSERT INTO knowledge_point (id, course_id, name, difficulty, prerequisite_id, order_no) VALUES (?, ?, ?, ?, ?, ?)",
                    (kp_id, c["id"], kp["name"], kp.get("difficulty", 2), prev_kp, kp_seq),
                )
                cur.execute(
                    "INSERT INTO resource_knowledge_point (resource_id, knowledge_point_id) VALUES (?, ?)",
                    (r_id, kp_id),
                )
                prev_kp = kp_id

    conn.commit()
    cur.execute("SELECT COUNT(*) FROM course")
    print("courses:", cur.fetchone()[0])
    cur.execute("SELECT COUNT(*) FROM chapter")
    print("chapters:", cur.fetchone()[0])
    cur.execute("SELECT COUNT(*) FROM course_resource")
    print("resources:", cur.fetchone()[0])
    cur.execute("SELECT COUNT(*) FROM knowledge_point")
    print("knowledge_points:", cur.fetchone()[0])
    conn.close()
    print("done")


if __name__ == "__main__":
    main()
