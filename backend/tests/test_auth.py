def test_login_and_me(client, headers):
    resp = client.get("/api/v1/auth/me", headers=headers["student"])
    body = resp.json()
    assert resp.status_code == 200
    assert body["code"] == 200
    assert body["data"]["username"] == "student"
    assert body["data"]["role"] == "student"


def test_login_wrong_password(client):
    resp = client.post("/api/v1/auth/login", json={"username": "student", "password": "bad-pass"})
    assert resp.status_code == 401
    assert resp.json() == {"code": 401, "message": "用户名或密码错误", "data": None}


def test_register_and_login(client):
    resp = client.post("/api/v1/auth/register", json={
        "username": "new_student", "password": "pass1234", "role": "student",
        "name": "新同学", "studentNo": "20250001", "major": "软件工程",
    })
    assert resp.status_code == 200
    assert resp.json()["data"]["role"] == "student"
    login = client.post("/api/v1/auth/login", json={"username": "new_student", "password": "pass1234"})
    assert login.status_code == 200
    assert login.json()["data"]["token"]


def test_register_rejects_admin_and_duplicate(client):
    bad_role = client.post("/api/v1/auth/register", json={
        "username": "hacker", "password": "pass1234", "role": "admin",
    })
    assert bad_role.status_code == 400
    dup = client.post("/api/v1/auth/register", json={
        "username": "student", "password": "pass1234", "role": "student",
    })
    assert dup.status_code == 400


def test_missing_or_invalid_token(client):
    assert client.get("/api/v1/qa/history").status_code == 401
    resp = client.get("/api/v1/qa/history", headers={"Authorization": "Bearer invalid.token"})
    assert resp.status_code == 401


def test_role_forbidden(client, headers):
    resp = client.post("/api/v1/qa/ask", headers=headers["teacher"],
                       json={"courseId": "CS101", "question": "什么是栈"})
    assert resp.status_code == 403
    assert resp.json()["code"] == 403
