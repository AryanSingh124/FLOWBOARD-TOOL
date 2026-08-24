import bcrypt
from database import get_db, init_db

def seed():
    init_db()
    conn = get_db()
    cursor = conn.cursor()

    # Clear existing data
    cursor.execute("DELETE FROM activity_logs")
    cursor.execute("DELETE FROM notifications")
    cursor.execute("DELETE FROM comments")
    cursor.execute("DELETE FROM subtasks")
    cursor.execute("DELETE FROM task_tags")
    cursor.execute("DELETE FROM task_assignees")
    cursor.execute("DELETE FROM tasks")
    cursor.execute("DELETE FROM columns")
    cursor.execute("DELETE FROM project_members")
    cursor.execute("DELETE FROM projects")
    cursor.execute("DELETE FROM users")

    def hash_pwd(pwd):
        return bcrypt.hashpw(pwd.encode('utf-8'), bcrypt.gensalt()).decode('utf-8')

    default_pwd = hash_pwd('password123')

    # 1. Users
    users_data = [
        ('Alex River', 'alex@flowboard.dev', default_pwd, 'https://images.unsplash.com/photo-1534528741775-53994a69daeb?w=150&auto=format&fit=crop&q=80', 'Project Lead'),
        ('Sarah Chen', 'sarah@flowboard.dev', default_pwd, 'https://images.unsplash.com/photo-1494790108377-be9c29b29330?w=150&auto=format&fit=crop&q=80', 'Senior Developer'),
        ('Michael Vance', 'michael@flowboard.dev', default_pwd, 'https://images.unsplash.com/photo-1507003211169-0a1dd7228f2d?w=150&auto=format&fit=crop&q=80', 'Product Designer'),
        ('Elena Rostova', 'elena@flowboard.dev', default_pwd, 'https://images.unsplash.com/photo-1517841905240-472988babdf9?w=150&auto=format&fit=crop&q=80', 'QA Specialist')
    ]

    user_ids = []
    for name, email, pwd, avatar, role in users_data:
        cursor.execute(
            "INSERT INTO users (name, email, password_hash, avatar_url, role) VALUES (?, ?, ?, ?, ?)",
            (name, email, pwd, avatar, role)
        )
        user_ids.append(cursor.lastrowid)

    alex_id, sarah_id, michael_id, elena_id = user_ids

    # 2. Projects
    cursor.execute(
        "INSERT INTO projects (name, description, owner_id) VALUES (?, ?, ?)",
        ("Nexus Mobile App 2.0", "Complete redesign and native overhaul of our flagship iOS & Android application.", alex_id)
    )
    proj1_id = cursor.lastrowid

    cursor.execute(
        "INSERT INTO projects (name, description, owner_id) VALUES (?, ?, ?)",
        ("Cloud Infrastructure Migration", "Migrate legacy microservices to high-performance Kubernetes clusters.", sarah_id)
    )
    proj2_id = cursor.lastrowid

    # Project Members
    for uid in user_ids:
        cursor.execute("INSERT INTO project_members (project_id, user_id, role) VALUES (?, ?, ?)", (proj1_id, uid, 'Admin' if uid == alex_id else 'Member'))
        cursor.execute("INSERT INTO project_members (project_id, user_id, role) VALUES (?, ?, ?)", (proj2_id, uid, 'Admin' if uid == sarah_id else 'Member'))

    # 3. Columns for Project 1
    cols_proj1 = [
        ("Backlog", 0),
        ("In Progress", 1),
        ("Code Review", 2),
        ("Completed", 3)
    ]
    col_ids1 = {}
    for title, pos in cols_proj1:
        cursor.execute("INSERT INTO columns (project_id, title, position) VALUES (?, ?, ?)", (proj1_id, title, pos))
        col_ids1[title] = cursor.lastrowid

    # Columns for Project 2
    cols_proj2 = [
        ("Planning", 0),
        ("In Migration", 1),
        ("Validation", 2),
        ("Live in Production", 3)
    ]
    col_ids2 = {}
    for title, pos in cols_proj2:
        cursor.execute("INSERT INTO columns (project_id, title, position) VALUES (?, ?, ?)", (proj2_id, title, pos))
        col_ids2[title] = cursor.lastrowid

    # 4. Tasks for Project 1
    tasks1 = [
        {
            "column": "In Progress",
            "title": "Dark Mode & UI Design Tokens",
            "desc": "Implement smooth CSS custom properties, glassmorphic cards, and auto theme detection.",
            "priority": "high",
            "due": "2026-08-30",
            "created_by": michael_id,
            "assignees": [michael_id, sarah_id],
            "tags": [("UI/UX", "#8b5cf6"), ("Design System", "#ec4899")],
            "subtasks": [
                ("Define color palette variables", 1),
                ("Add toggle switch component", 1),
                ("Apply dark mode styling to modals", 0)
            ],
            "comments": [
                (sarah_id, "I've added the CSS variables for glassmorphism. Looks super sleek!"),
                (alex_id, "Great work! Make sure contrast ratios pass WCAG AA standards.")
            ]
        },
        {
            "column": "In Progress",
            "title": "OAuth2 & JWT Auth Refactoring",
            "desc": "Secure endpoints using JWT bearer tokens and password hashing via bcrypt.",
            "priority": "urgent",
            "due": "2026-08-27",
            "created_by": sarah_id,
            "assignees": [sarah_id, alex_id],
            "tags": [("Security", "#ef4444"), ("Backend", "#3b82f6")],
            "subtasks": [
                ("Implement token refresh endpoint", 1),
                ("Add authorization headers in web client", 1),
                ("Add Quick Demo Account switcher", 1)
            ],
            "comments": [
                (alex_id, "Security audit passed. Demo switcher is working great for instant logins.")
            ]
        },
        {
            "column": "Backlog",
            "title": "Real-time WebSocket Sync Engine",
            "desc": "Enable instant WebSocket broad-casting when tasks are dragged, comments added, or assignees changed.",
            "priority": "urgent",
            "due": "2026-09-01",
            "created_by": alex_id,
            "assignees": [sarah_id],
            "tags": [("WebSockets", "#06b6d4"), ("Realtime", "#10b981")],
            "subtasks": [
                ("Setup WebSocket broadcast server", 1),
                ("Hook up client listener events", 0),
                ("Add active user presence indicators", 0)
            ],
            "comments": []
        },
        {
            "column": "Code Review",
            "title": "Automated E2E Testing Suite",
            "desc": "Configure Cypress and Playwright tests for core user journeys: board editing, task updates.",
            "priority": "medium",
            "due": "2026-08-28",
            "created_by": elena_id,
            "assignees": [elena_id],
            "tags": [("QA", "#f59e0b"), ("Automation", "#6366f1")],
            "subtasks": [
                ("Write auth flow tests", 1),
                ("Write task card drag and drop tests", 1)
            ],
            "comments": [
                (elena_id, "Test suites passed locally! Ready for final review.")
            ]
        },
        {
            "column": "Completed",
            "title": "Project Setup & Database Schema",
            "desc": "Initial repository structure, SQLite table definitions, foreign keys, and indexes.",
            "priority": "high",
            "due": "2026-08-24",
            "created_by": alex_id,
            "assignees": [alex_id, sarah_id],
            "tags": [("Database", "#10b981"), ("Core", "#64748b")],
            "subtasks": [
                ("Create ERD diagram", 1),
                ("Build SQLite database layer", 1)
            ],
            "comments": [
                (alex_id, "Database schema verified with foreign key cascade options.")
            ]
        }
    ]

    for tpos, tdata in enumerate(tasks1):
        cid = col_ids1[tdata["column"]]
        cursor.execute(
            """INSERT INTO tasks (column_id, project_id, title, description, priority, due_date, position, created_by)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (cid, proj1_id, tdata["title"], tdata["desc"], tdata["priority"], tdata["due"], tpos, tdata["created_by"])
        )
        task_id = cursor.lastrowid

        for uid in tdata["assignees"]:
            cursor.execute("INSERT INTO task_assignees (task_id, user_id) VALUES (?, ?)", (task_id, uid))

        for tag_name, tag_color in tdata["tags"]:
            cursor.execute("INSERT INTO task_tags (task_id, tag_name, color) VALUES (?, ?, ?)", (task_id, tag_name, tag_color))

        for st_title, st_comp in tdata["subtasks"]:
            cursor.execute("INSERT INTO subtasks (task_id, title, completed) VALUES (?, ?, ?)", (task_id, st_title, st_comp))

        for c_uid, c_text in tdata["comments"]:
            cursor.execute("INSERT INTO comments (task_id, user_id, content) VALUES (?, ?, ?)", (task_id, c_uid, c_text))

        # Log action
        cursor.execute(
            "INSERT INTO activity_logs (project_id, task_id, user_id, action, details) VALUES (?, ?, ?, ?, ?)",
            (proj1_id, task_id, tdata["created_by"], "created_task", f"Created task '{tdata['title']}'")
        )

    # 5. Notifications
    cursor.execute(
        "INSERT INTO notifications (user_id, title, message, link) VALUES (?, ?, ?, ?)",
        (alex_id, "New comment on OAuth2 task", "Sarah Chen commented on 'OAuth2 & JWT Auth Refactoring'", "/task/2")
    )
    cursor.execute(
        "INSERT INTO notifications (user_id, title, message, link) VALUES (?, ?, ?, ?)",
        (sarah_id, "Assigned to Urgent Task", "Alex River assigned you to 'Real-time WebSocket Sync Engine'", "/task/3")
    )

    conn.commit()
    conn.close()
    print("Seed data inserted successfully.")

if __name__ == '__main__':
    seed()
