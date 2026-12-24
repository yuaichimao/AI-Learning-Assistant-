import io
import zipfile

from app.services.document_processor import extract_file_text


def _make_pptx(text):
    buf = io.BytesIO()
    slide = (
        '<p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
        'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
        '<p:cSld><p:spTree><p:sp><p:txBody><a:p><a:r><a:t>'
        + text +
        '</a:t></a:r></a:p></p:txBody></p:sp></p:spTree></p:cSld></p:sld>'
    )
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("ppt/slides/slide1.xml", slide)
    return buf.getvalue()


def _make_pdf(text):
    nl = bytes([10])
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode("latin-1")
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length " + str(len(stream)).encode() + b" >>" + nl + b"stream" + nl + stream + nl + b"endstream",
    ]
    out = bytearray(b"%PDF-1.4") + nl
    offsets = [0]
    for i, obj in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj".encode() + nl + obj + nl + b"endobj" + nl
    xref = len(out)
    out += f"xref".encode() + nl + f"0 {len(objs) + 1}".encode() + nl
    out += b"0000000000 65535 f " + nl
    for off in offsets[1:]:
        out += f"{off:010d} 00000 n ".encode() + nl
    out += b"trailer" + nl + f"<< /Size {len(objs) + 1} /Root 1 0 R >>".encode() + nl
    out += b"startxref" + nl + str(xref).encode() + nl + b"%%EOF" + nl
    return bytes(out)


def test_teacher_upload_records(client, headers):
    upload = client.post("/api/v1/resources", headers=headers["teacher"],
                         data={"title": "上传记录测试资源", "chapterId": "ch_1", "content": "上传记录测试正文。", "category": "exercise"}).json()["data"]
    assert upload["category"] == "exercise" and upload["categoryText"] == "习题"
    mine = client.get("/api/v1/resources/mine", headers=headers["teacher"]).json()["data"]
    assert any(r["id"] == upload["id"] and r["category"] == "exercise" for r in mine)
    assert client.get("/api/v1/resources/mine", headers=headers["student"]).status_code == 403

    # 多文件上传且不选课程/章节/分类，由审批与处理 Agent 根据文件名和正文自动判断
    multi = client.post(
        "/api/v1/resources", headers=headers["teacher"],
        files=[
            ("files", ("线性表练习.txt", "线性表练习题：顺序表支持随机访问，链表插入删除方便。".encode("utf-8"), "text/plain")),
            ("files", ("栈与队列课本.txt", "栈是后进先出的线性表，队列是先进先出的线性表。".encode("utf-8"), "text/plain")),
            ("files", ("数据结构整本课本.txt", "数据结构整本课本：第1章线性表，第2章栈与队列，第3章树与二叉树。".encode("utf-8"), "text/plain")),
            ("files", ("数据结构期中习题.txt", "数据结构期中习题：线性表和栈队列。".encode("utf-8"), "text/plain")),
            ("files", ("数据结构期末试卷.txt", "数据结构期末试卷：线性表、树、图与查找排序。".encode("utf-8"), "text/plain")),
        ],
    )
    assert multi.status_code == 200, multi.text
    payload = multi.json()["data"]
    assert payload["count"] == 5
    by_title = {x["title"]: x for x in payload["items"]}
    assert by_title["线性表练习"]["chapterId"] == "ch_1"
    assert by_title["线性表练习"]["category"] == "exercise"
    assert by_title["栈与队列课本"]["chapterId"] == "ch_2"
    assert by_title["栈与队列课本"]["category"] == "textbook"
    assert by_title["栈与队列课本"]["categoryText"] == "课本"
    whole_book = by_title["数据结构整本课本"]
    assert whole_book["courseId"] == "CS101" and whole_book["chapterId"] == ""
    assert whole_book["scope"] == "course" and whole_book["scopeText"] == "全课程/整本"
    assert whole_book["category"] == "textbook" and whole_book["categoryText"] == "课本"
    midterm = by_title["数据结构期中习题"]
    assert midterm["courseId"] == "CS101" and midterm["chapterId"] == ""
    assert midterm["scope"] == "midterm" and midterm["scopeText"] == "期中"
    assert midterm["category"] == "exercise" and midterm["categoryText"] == "习题"
    final = by_title["数据结构期末试卷"]
    assert final["courseId"] == "CS101" and final["chapterId"] == ""
    assert final["scope"] == "final" and final["scopeText"] == "期末"
    assert final["category"] == "exercise"
    assert all(x["courseId"] == "CS101" and x["status"] == "pending" for x in payload["items"])

    # 课程简称也要归到已有课程，不能新建“数构”课程
    alias_upload = client.post(
        "/api/v1/resources", headers=headers["teacher"],
        files=[("files", ("数构及其原理 第1章 线性表.txt", "数构及其原理第1章线性表：顺序表支持随机访问。".encode("utf-8"), "text/plain"))],
    )
    assert alias_upload.status_code == 200, alias_upload.text
    alias_item = alias_upload.json()["data"]["items"][0]
    assert alias_item["courseId"] == "CS101" and alias_item["courseName"] == "数据结构"

    # 不属于现有课程/章节的文件，由审批与处理 Agent 自动新建课程、章节和知识点
    new_course_upload = client.post(
        "/api/v1/resources", headers=headers["teacher"],
        files=[
            ("files", ("人工智能导论 第1章 概述.txt", "人工智能的基本概念、发展历史和应用领域。".encode("utf-8"), "text/plain")),
            ("files", ("人工智能导论 第2章 机器学习.txt", "机器学习是人工智能的重要分支，包括监督学习和无监督学习。".encode("utf-8"), "text/plain")),
        ],
    )
    assert new_course_upload.status_code == 200, new_course_upload.text
    new_items = new_course_upload.json()["data"]["items"]
    assert len(new_items) == 2
    assert new_items[0]["courseName"] == "人工智能导论"
    assert new_items[0]["courseId"] == new_items[1]["courseId"]
    assert "第1章" in new_items[0]["chapterTitle"] and "第2章" in new_items[1]["chapterTitle"]
    assert new_items[0]["scope"] == "chapter" and new_items[0]["status"] == "pending"
    new_course_id = new_items[0]["courseId"]
    assert any(c["id"] == new_course_id and c["name"] == "人工智能导论"
               for c in client.get("/api/v1/courses", headers=headers["student"]).json()["data"])
    new_kps = client.get(f"/api/v1/courses/{new_course_id}/knowledge-points", headers=headers["student"]).json()["data"]
    assert len(new_kps) >= 2
    approve_whole = client.post("/api/v1/admin/audit", headers=headers["admin"], json={
        "targetType": "resource", "targetId": whole_book["id"], "result": "approved", "remark": "整本课本通过",
    })
    assert approve_whole.status_code == 200, approve_whole.text
    lib = client.get("/api/v1/resources/library?courseId=CS101", headers=headers["student"]).json()["data"]
    whole_row = next(x for x in lib if x["id"] == whole_book["id"])
    assert whole_row["scope"] == "course" and "全课程" in whole_row["chapterTitle"]
    scoped = client.get("/api/v1/resources/library?courseId=CS101&scope=course", headers=headers["student"]).json()["data"]
    assert [x["id"] for x in scoped] == [whole_book["id"]]


def test_user_status_management(client, headers):
    users = client.get("/api/v1/admin/users", headers=headers["admin"]).json()["data"]
    assert {u["username"] for u in users} >= {"student", "teacher", "admin"}
    disable = client.put("/api/v1/admin/users/u_student/status", headers=headers["admin"],
                         json={"status": "disabled"})
    assert disable.status_code == 200
    login = client.post("/api/v1/auth/login", json={"username": "student", "password": "student123"})
    assert login.status_code == 403
    enable = client.put("/api/v1/admin/users/u_student/status", headers=headers["admin"],
                        json={"status": "active"})
    assert enable.status_code == 200
    self_disable = client.put("/api/v1/admin/users/u_admin/status", headers=headers["admin"],
                              json={"status": "disabled"})
    assert self_disable.status_code == 400


def test_teacher_courses_and_audit_records(client, headers):
    course = client.post("/api/v1/courses", headers=headers["teacher"],
                         json={"name": "软件测试", "description": "测试课程"}).json()["data"]
    assert course["name"] == "软件测试"
    chapter = client.post(f"/api/v1/courses/{course['id']}/chapters", headers=headers["teacher"],
                          json={"courseId": course["id"], "title": "第1章 测试基础", "orderNo": 1})
    assert chapter.status_code == 200
    chapters = client.get(f"/api/v1/courses/{course['id']}/chapters", headers=headers["student"]).json()["data"]
    assert chapters[0]["title"] == "第1章 测试基础"
    duplicate_chapter = client.post(f"/api/v1/courses/{course['id']}/chapters", headers=headers["teacher"],
                                    json={"courseId": course["id"], "title": "第1章 测试基础", "orderNo": 2})
    assert duplicate_chapter.status_code == 400
    assert client.post("/api/v1/courses", headers=headers["student"], json={"name": "无权限"}).status_code == 403

    mismatch_upload = client.post("/api/v1/resources", headers=headers["teacher"],
                                  data={"title": "跨课程知识点资料", "chapterId": "ch_1",
                                        "knowledgePointIds": "kp_6", "content": "线性表基础内容。"})
    assert mismatch_upload.status_code == 400

    upload = client.post("/api/v1/resources", headers=headers["teacher"],
                         data={"title": "审核记录测试资源", "chapterId": "ch_1", "content": "审核记录测试正文。"})
    assert upload.status_code == 200
    rid = upload.json()["data"]["id"]
    audit = client.post("/api/v1/admin/audit", headers=headers["admin"],
                        json={"targetType": "resource", "targetId": rid, "result": "approved", "remark": "审核通过"})
    assert audit.status_code == 200
    records = client.get("/api/v1/admin/audit-records", headers=headers["admin"]).json()["data"]
    assert any(r["targetId"] == rid and r["result"] == "approved" for r in records)
    assert client.post("/api/v1/admin/courses", headers=headers["admin"],
                       json={"name": "不应存在的课程"}).status_code in {404, 405}

    ok_upload = client.post("/api/v1/resources", headers=headers["teacher"],
                            data={"title": "AI 审批通过资源", "chapterId": "ch_1", "content": "线性表是有序数据元素的集合，支持插入删除和查找。"}).json()["data"]
    ok_review = client.post(f"/api/v1/admin/resources/{ok_upload['id']}/ai-review", headers=headers["admin"])
    assert ok_review.status_code == 200
    assert ok_review.json()["data"]["status"] == "approved"
    assert ok_review.json()["data"]["decision"] == "approved"

    unrelated_upload = client.post("/api/v1/resources", headers=headers["teacher"],
                                   data={"title": "天气随笔", "chapterId": "ch_1", "content": "今天天气晴朗，适合出去散步和看电影。"}).json()["data"]
    unrelated_review = client.post(f"/api/v1/admin/resources/{unrelated_upload['id']}/ai-review", headers=headers["admin"])
    assert unrelated_review.status_code == 200
    assert unrelated_review.json()["data"]["status"] == "rejected"

    # 审批与处理 Agent 不做重复检查，内容相同的资料也允许通过
    dup_upload = client.post("/api/v1/resources", headers=headers["teacher"],
                             data={"title": "AI 审批重复资源", "chapterId": "ch_1", "content": "线性表是有序数据元素的集合，支持插入删除和查找。"}).json()["data"]
    dup_review = client.post(f"/api/v1/admin/resources/{dup_upload['id']}/ai-review", headers=headers["admin"])
    assert dup_review.status_code == 200
    assert dup_review.json()["data"]["status"] == "approved"

    bad_upload = client.post("/api/v1/resources", headers=headers["teacher"],
                             data={"title": "AI 审批驳回资源", "chapterId": "ch_1", "content": "本课程可以提供代考服务，加QQ联系。"}).json()["data"]
    bad_review = client.post(f"/api/v1/admin/resources/{bad_upload['id']}/ai-review", headers=headers["admin"])
    assert bad_review.status_code == 200
    assert bad_review.json()["data"]["status"] == "rejected"

    # PPTX / PDF 由审批与处理 Agent 转成可读正文并写入 RAG 知识库
    pptx_upload = client.post(
        "/api/v1/resources", headers=headers["teacher"],
        data={"title": "线性表链式存储课件", "chapterId": "ch_1", "knowledgePointIds": "kp_1", "content": ""},
        files={"file": ("ch1_linked.pptx", _make_pptx("线性表采用链式存储，每个结点由数据域和指针域组成，插入和删除时只需要修改指针。"),
                        "application/vnd.openxmlformats-officedocument.presentationml.presentation")},
    )
    assert pptx_upload.status_code == 200, pptx_upload.text
    pptx_data = pptx_upload.json()["data"]
    assert pptx_data["status"] == "pending"
    pptx_review = client.post(f"/api/v1/admin/resources/{pptx_data['id']}/ai-review", headers=headers["admin"])
    assert pptx_review.status_code == 200, pptx_review.text
    reviewed = pptx_review.json()["data"]
    assert reviewed["status"] == "approved", reviewed
    assert reviewed["chunks"] >= 1 and reviewed["textChars"] > 10
    mine = client.get("/api/v1/resources/mine", headers=headers["teacher"]).json()["data"]
    assert next(r for r in mine if r["id"] == pptx_data["id"])["status"] == "approved"

    # 无法解析的旧版 .ppt 会进入“未通过”并返回原因
    old_ppt = client.post(
        "/api/v1/resources", headers=headers["teacher"],
        data={"title": "旧版格式课件", "chapterId": "ch_1", "content": ""},
        files={"file": ("old_ch1.ppt", b"legacy binary", "application/vnd.ms-powerpoint")},
    )
    assert old_ppt.status_code == 200, old_ppt.text
    old_review = client.post(f"/api/v1/admin/resources/{old_ppt.json()['data']['id']}/ai-review",
                             headers=headers["admin"]).json()["data"]
    assert old_review["status"] == "rejected"
    assert ".pptx" in old_review["reason"]
    mine = client.get("/api/v1/resources/mine", headers=headers["teacher"]).json()["data"]
    old_row = next(r for r in mine if r["id"] == old_ppt.json()["data"]["id"])
    assert old_row["status"] == "rejected" and ".pptx" in old_row["auditRemark"]

    # PDF 文本提取（pypdf）
    assert "Linear list" in extract_file_text("pdf", _make_pdf("Linear list linked storage and pointer"))

    delete = client.delete(f"/api/v1/admin/resources/{ok_upload['id']}", headers=headers["admin"])
    assert delete.status_code == 200
    ids = [r["id"] for r in client.get("/api/v1/admin/resources", headers=headers["admin"]).json()["data"]]
    assert ok_upload["id"] not in ids
    assert client.delete(f"/api/v1/admin/resources/{bad_upload['id']}", headers=headers["student"]).status_code == 403


def test_resource_favorites_toggle(client, headers):
    toggle = client.post("/api/v1/favorites", headers=headers["student"],
                         json={"targetType": "resource", "targetId": "r_1"})
    assert toggle.status_code == 200 and toggle.json()["data"]["favorited"] is True
    listed = client.get("/api/v1/favorites?targetType=resource", headers=headers["student"]).json()["data"]
    fav_item = next(x for x in listed if x["targetId"] == "r_1")
    assert fav_item["title"] == "线性表课件"
    assert fav_item["courseName"] == "数据结构"
    again = client.post("/api/v1/favorites", headers=headers["student"],
                        json={"targetType": "resource", "targetId": "r_1"})
    assert again.json()["data"]["favorited"] is False
    missing = client.post("/api/v1/favorites", headers=headers["student"],
                          json={"targetType": "resource", "targetId": "no_such"})
    assert missing.status_code == 404

    path_fav = client.post("/api/v1/favorites", headers=headers["student"],
                           json={"targetType": "path", "targetId": "any_path"})
    assert path_fav.status_code == 400
