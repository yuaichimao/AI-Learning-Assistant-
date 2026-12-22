from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.models import (
    Admin,
    AIConfig,
    Chapter,
    Course,
    CourseResource,
    KnowledgePoint,
    ResourceKnowledgePoint,
    Student,
    Teacher,
    User,
)


def seed_demo(db: Session) -> None:
    """初始化演示数据：三个角色账号、一门课程、知识点与已审核资源。"""
    if db.query(User).first():
        return

    users = [
        User(id="u_admin", username="admin", password_hash=hash_password("admin123"),
             role="admin", name="系统管理员"),
        User(id="u_teacher", username="teacher", password_hash=hash_password("teacher123"),
             role="teacher", name="王老师"),
        User(id="u_student", username="student", password_hash=hash_password("student123"),
             role="student", name="李明"),
    ]
    db.add_all(users)
    db.flush()
    db.add(Admin(user_id="u_admin", level=1))
    db.add(Teacher(user_id="u_teacher", teacher_no="T001", department="计算机学院"))
    db.add(Student(user_id="u_student", student_no="2025120382", major="软件工程", grade="2025"))

    db.add(Course(id="CS101", name="数据结构", description="线性表、栈队列、树、图与查找排序", credit=4.0))
    db.add(Course(id="CS102", name="Python程序设计", description="Python 基础与工程实践", credit=2.0))
    db.flush()

    chapters = [
        Chapter(id="ch_1", course_id="CS101", title="第1章 线性表", order_no=1),
        Chapter(id="ch_2", course_id="CS101", title="第2章 栈与队列", order_no=2),
        Chapter(id="ch_3", course_id="CS101", title="第3章 树与二叉树", order_no=3),
        Chapter(id="ch_4", course_id="CS101", title="第4章 图", order_no=4),
        Chapter(id="ch_5", course_id="CS101", title="第5章 查找与排序", order_no=5),
        Chapter(id="ch_6", course_id="CS102", title="第1章 基础语法", order_no=1),
    ]
    db.add_all(chapters)

    kps = [
        KnowledgePoint(id="kp_1", course_id="CS101", name="线性表", difficulty=1, order_no=1),
        KnowledgePoint(id="kp_2", course_id="CS101", name="栈与队列", difficulty=2, prerequisite_id="kp_1", order_no=2),
        KnowledgePoint(id="kp_3", course_id="CS101", name="树与二叉树", difficulty=3, prerequisite_id="kp_1", order_no=3),
        KnowledgePoint(id="kp_4", course_id="CS101", name="图", difficulty=4, prerequisite_id="kp_3", order_no=4),
        KnowledgePoint(id="kp_5", course_id="CS101", name="查找与排序", difficulty=3, prerequisite_id="kp_1", order_no=5),
        KnowledgePoint(id="kp_6", course_id="CS102", name="变量与数据类型", difficulty=1, order_no=1),
    ]
    db.add_all(kps)

    resources = [
        ("r_1", "ch_1", "线性表课件", "线性表是n个数据元素的有限序列，顺序表用连续存储单元保存元素，支持随机访问；链表通过指针连接结点，插入和删除只需修改指针，查找需要从头遍历。"),
        ("r_2", "ch_2", "栈与队列课件", "栈是后进先出的线性表，只允许在栈顶插入和删除；队列是先进先出的线性表，队尾入队、队头出队。循环队列用取模运算解决假溢出问题。"),
        ("r_3", "ch_3", "二叉树课件", "二叉树每个结点最多有两个孩子。二叉树有先序、中序、后序和层序遍历；完全二叉树可以用数组顺序存储，哈夫曼树用于构造最优前缀编码。"),
        ("r_4", "ch_4", "图课件", "图由顶点和边组成，可以用邻接矩阵和邻接表存储。深度优先搜索借助栈或递归，广度优先搜索借助队列；最小生成树有Prim和Kruskal算法，最短路径有Dijkstra算法。"),
        ("r_5", "ch_5", "查找与排序课件", "顺序查找逐个比较关键字，折半查找要求表有序。冒泡排序、插入排序和选择排序时间复杂度为O(n^2)，快速排序平均时间复杂度为O(nlogn)，归并排序稳定但需要额外空间。"),
        ("r_6", "ch_6", "Python基础讲义", "Python 使用缩进表示代码块，变量不需要提前声明类型，常用数据类型包括整数、浮点数、字符串、列表、字典和集合。"),
    ]
    chapter_course = {ch.id: ch.course_id for ch in chapters}
    for rid, chid, title, content in resources:
        db.add(CourseResource(
            id=rid, chapter_id=chid, course_id=chapter_course.get(chid, ""), teacher_id="u_teacher", title=title,
            file_type="md", file_size=len(content.encode("utf-8")), content=content,
            status="approved", index_status="indexed", kb_version=1,
        ))
    db.flush()
    for rid, chid, title, content in resources[:5]:
        db.add(ResourceKnowledgePoint(resource_id=rid, knowledge_point_id={
            "r_1": "kp_1", "r_2": "kp_2", "r_3": "kp_3", "r_4": "kp_4", "r_5": "kp_5",
        }[rid]))
    db.add(AIConfig(id=1, provider="mock", model="deepseek-flash", enabled=False, timeout=90.0))
    db.commit()
