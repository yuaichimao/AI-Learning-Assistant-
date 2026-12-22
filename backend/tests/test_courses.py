def test_list_courses(client, headers):
    resp = client.get("/api/v1/courses", headers=headers["student"])
    assert resp.status_code == 200
    ids = [c["id"] for c in resp.json()["data"]]
    assert ids == ["CS101", "CS102"]


def test_list_course_resources(client, headers):
    resp = client.get("/api/v1/courses/CS101/resources", headers=headers["student"])
    assert resp.status_code == 200
    data = resp.json()["data"]
    assert len(data) == 5
    assert all(r["indexStatus"] == "indexed" for r in data)
    assert all(r["category"] == "courseware" and r["categoryText"] == "课件" for r in data)


def test_keyword_search(client, headers):
    resp = client.get("/api/v1/courses/CS101/resources?q=二叉树", headers=headers["student"])
    data = resp.json()["data"]
    assert [r["id"] for r in data] == ["r_3"]


def test_course_not_found(client, headers):
    resp = client.get("/api/v1/courses/NO_SUCH/resources", headers=headers["student"])
    assert resp.status_code == 404


def test_chapters_and_knowledge_points(client, headers):
    chapters = client.get("/api/v1/courses/CS101/chapters", headers=headers["student"]).json()["data"]
    assert len(chapters) == 5
    assert chapters[0]["id"] == "ch_1"
    kps = client.get("/api/v1/courses/CS101/knowledge-points", headers=headers["student"]).json()["data"]
    assert len(kps) == 5
    assert any(k["id"] == "kp_1" and k["name"] == "线性表" for k in kps)
