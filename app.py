import os
import json
import sqlite3
import datetime
import threading
import asyncio
from flask import Flask, request, jsonify, send_from_directory, g
import bcrypt
import jwt
import websockets

from database import get_db, init_db
from seed_data import seed

SECRET_KEY = "flowboard_super_secret_jwt_key_2026"
WS_PORT = 8081

app = Flask(__name__, static_folder='static', static_url_path='')

# Ensure DB & Seed on startup if DB file doesn't exist or empty
db_file = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'flowboard.db')
if not os.path.exists(db_file):
    print("Database missing. Running initial seeding...")
    seed()
else:
    init_db()

# WebSocket client registry: set of websocket objects
CONNECTED_CLIENTS = set()
CLIENT_METADATA = {} # ws -> {"user_id": int, "project_id": int, "user_name": str}

def broadcast_ws_event(event_type, payload, target_project_id=None):
    """Broadcasting events to connected clients in an async loop thread"""
    message = json.dumps({"event": event_type, "data": payload})
    # Run in loop thread
    if hasattr(app, 'ws_loop') and app.ws_loop:
        asyncio.run_coroutine_threadsafe(_async_broadcast(message, target_project_id), app.ws_loop)

async def _async_broadcast(message, target_project_id):
    if not CONNECTED_CLIENTS:
        return
    for ws in list(CONNECTED_CLIENTS):
        try:
            meta = CLIENT_METADATA.get(ws, {})
            # If target project specified, only send to users viewing that project or ALL
            if target_project_id is None or meta.get('project_id') == target_project_id or meta.get('project_id') is None:
                await ws.send(message)
        except Exception:
            pass

async def ws_handler(websocket, path=None):
    CONNECTED_CLIENTS.add(websocket)
    CLIENT_METADATA[websocket] = {"user_id": None, "project_id": None, "user_name": "Guest"}
    try:
        async for message in websocket:
            try:
                data = json.loads(message)
                action = data.get("action")
                if action == "subscribe":
                    token = data.get("token")
                    project_id = data.get("project_id")
                    user_id = None
                    user_name = "Guest"
                    if token:
                        try:
                            decoded = jwt.decode(token, SECRET_KEY, algorithms=["HS256"])
                            user_id = decoded.get("user_id")
                            user_name = decoded.get("name", "User")
                        except Exception:
                            pass
                    CLIENT_METADATA[websocket] = {
                        "user_id": user_id,
                        "project_id": project_id,
                        "user_name": user_name
                    }
                    # Send presence sync
                    active_users = []
                    for ws, m in CLIENT_METADATA.items():
                        if m.get("project_id") == project_id and m.get("user_name"):
                            active_users.append({"user_id": m.get("user_id"), "name": m.get("user_name")})
                    await _async_broadcast(json.dumps({"event": "presence:update", "data": {"project_id": project_id, "active_users": active_users}}), project_id)
            except Exception as e:
                pass
    finally:
        meta = CLIENT_METADATA.pop(websocket, {})
        CONNECTED_CLIENTS.remove(websocket)
        proj_id = meta.get("project_id")
        if proj_id:
            active_users = []
            for ws, m in CLIENT_METADATA.items():
                if m.get("project_id") == proj_id and m.get("user_name"):
                    active_users.append({"user_id": m.get("user_id"), "name": m.get("user_name")})
            await _async_broadcast(json.dumps({"event": "presence:update", "data": {"project_id": proj_id, "active_users": active_users}}), proj_id)

def start_websocket_server():
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    app.ws_loop = loop
    
    async def run_server():
        async with websockets.serve(ws_handler, "0.0.0.0", WS_PORT):
            print(f"WebSocket Server running on port {WS_PORT}")
            await asyncio.Future()  # run forever

    try:
        loop.run_until_complete(run_server())
    except Exception as e:
        print(f"WebSocket server error: {e}")

ws_thread = threading.Thread(target=start_websocket_server, daemon=True)
ws_thread.start()

# --- Auth Middleware Helper ---
def get_current_user():
    auth_header = request.headers.get('Authorization')
    if not auth_header or not auth_header.startswith('Bearer '):
        return None
    token = auth_header.split(' ')[1]
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=["HS256"])
        return payload
    except Exception:
        return None

def login_required(f):
    from functools import wraps
    @wraps(f)
    def decorated(*args, **kwargs):
        user = get_current_user()
        if not user:
            return jsonify({"error": "Unauthorized"}), 401
        g.current_user = user
        return f(*args, **kwargs)
    return decorated

# Helper to format rows
def dict_factory(cursor, row):
    d = {}
    for idx, col in enumerate(cursor.description):
        d[col[0]] = row[idx]
    return d

# --- STATIC FILES ---
@app.route('/')
def index():
    return send_from_directory('static', 'index.html')

# --- AUTH ENDPOINTS ---
@app.route('/api/auth/register', methods=['POST'])
def register():
    data = request.json or {}
    name = data.get('name')
    email = data.get('email')
    password = data.get('password')
    role = data.get('role', 'Member')

    if not name or not email or not password:
        return jsonify({"error": "Name, email, and password required"}), 400

    db = get_db()
    cursor = db.cursor()
    cursor.execute("SELECT id FROM users WHERE email = ?", (email,))
    if cursor.fetchone():
        return jsonify({"error": "User with this email already exists"}), 400

    pwd_hash = bcrypt.hashpw(password.encode('utf-8'), bcrypt.gensalt()).decode('utf-8')
    avatar_url = f"https://api.dicebear.com/7.x/avataaars/svg?seed={name}"

    cursor.execute(
        "INSERT INTO users (name, email, password_hash, avatar_url, role) VALUES (?, ?, ?, ?, ?)",
        (name, email, pwd_hash, avatar_url, role)
    )
    db.commit()
    user_id = cursor.lastrowid

    # Automatically add to default projects
    cursor.execute("SELECT id FROM projects")
    for proj in cursor.fetchall():
        cursor.execute("INSERT OR IGNORE INTO project_members (project_id, user_id, role) VALUES (?, ?, ?)", (proj['id'], user_id, 'Member'))
    db.commit()

    token = jwt.encode({
        "user_id": user_id,
        "email": email,
        "name": name,
        "avatar_url": avatar_url,
        "role": role,
        "exp": datetime.datetime.utcnow() + datetime.timedelta(days=7)
    }, SECRET_KEY, algorithm="HS256")

    return jsonify({
        "token": token,
        "user": {"id": user_id, "name": name, "email": email, "avatar_url": avatar_url, "role": role}
    })

@app.route('/api/auth/login', methods=['POST'])
def login():
    data = request.json or {}
    email = data.get('email')
    password = data.get('password')

    if not email or not password:
        return jsonify({"error": "Email and password required"}), 400

    db = get_db()
    cursor = db.cursor()
    cursor.execute("SELECT * FROM users WHERE email = ?", (email,))
    user = cursor.fetchone()

    if not user or not bcrypt.checkpw(password.encode('utf-8'), user['password_hash'].encode('utf-8')):
        return jsonify({"error": "Invalid email or password"}), 401

    token = jwt.encode({
        "user_id": user['id'],
        "email": user['email'],
        "name": user['name'],
        "avatar_url": user['avatar_url'],
        "role": user['role'],
        "exp": datetime.datetime.utcnow() + datetime.timedelta(days=7)
    }, SECRET_KEY, algorithm="HS256")

    return jsonify({
        "token": token,
        "user": {
            "id": user['id'],
            "name": user['name'],
            "email": user['email'],
            "avatar_url": user['avatar_url'],
            "role": user['role']
        }
    })

@app.route('/api/auth/me', methods=['GET'])
@login_required
def me():
    db = get_db()
    cursor = db.cursor()
    cursor.execute("SELECT id, name, email, avatar_url, role FROM users WHERE id = ?", (g.current_user['user_id'],))
    user = cursor.fetchone()
    if not user:
        return jsonify({"error": "User not found"}), 404
    return jsonify(dict(user))

@app.route('/api/users', methods=['GET'])
@login_required
def list_users():
    db = get_db()
    cursor = db.cursor()
    cursor.execute("SELECT id, name, email, avatar_url, role FROM users")
    users = [dict(row) for row in cursor.fetchall()]
    return jsonify(users)

# --- PROJECTS ENDPOINTS ---
@app.route('/api/projects', methods=['GET'])
@login_required
def get_projects():
    db = get_db()
    cursor = db.cursor()
    user_id = g.current_user['user_id']
    cursor.execute("""
        SELECT p.*, u.name as owner_name,
               (SELECT COUNT(*) FROM tasks WHERE project_id = p.id) as task_count,
               (SELECT COUNT(*) FROM tasks WHERE project_id = p.id AND column_id IN (SELECT id FROM columns WHERE title LIKE '%Complete%' OR title LIKE '%Done%')) as completed_task_count
        FROM projects p
        JOIN project_members pm ON p.id = pm.project_id
        JOIN users u ON p.owner_id = u.id
        WHERE pm.user_id = ?
        ORDER BY p.created_at DESC
    """, (user_id,))
    projects = [dict(row) for row in cursor.fetchall()]
    return jsonify(projects)

@app.route('/api/projects', methods=['POST'])
@login_required
def create_project():
    data = request.json or {}
    name = data.get('name')
    description = data.get('description', '')
    owner_id = g.current_user['user_id']

    if not name:
        return jsonify({"error": "Project name is required"}), 400

    db = get_db()
    cursor = db.cursor()
    cursor.execute("INSERT INTO projects (name, description, owner_id) VALUES (?, ?, ?)", (name, description, owner_id))
    project_id = cursor.lastrowid

    # Add owner as admin member
    cursor.execute("INSERT INTO project_members (project_id, user_id, role) VALUES (?, ?, ?)", (project_id, owner_id, 'Admin'))

    # Add default team members
    cursor.execute("SELECT id FROM users WHERE id != ?", (owner_id,))
    for other_user in cursor.fetchall():
        cursor.execute("INSERT INTO project_members (project_id, user_id, role) VALUES (?, ?, ?)", (project_id, other_user['id'], 'Member'))

    # Add default Kanban columns
    default_columns = ["Backlog", "To Do", "In Progress", "Code Review", "Completed"]
    for pos, col_title in enumerate(default_columns):
        cursor.execute("INSERT INTO columns (project_id, title, position) VALUES (?, ?, ?)", (project_id, col_title, pos))

    db.commit()

    broadcast_ws_event("project:created", {"project_id": project_id, "name": name})

    return jsonify({"id": project_id, "name": name, "description": description, "owner_id": owner_id})

@app.route('/api/projects/<int:project_id>', methods=['GET'])
@login_required
def get_project_detail(project_id):
    db = get_db()
    cursor = db.cursor()
    cursor.execute("SELECT p.*, u.name as owner_name FROM projects p JOIN users u ON p.owner_id = u.id WHERE p.id = ?", (project_id,))
    project = cursor.fetchone()
    if not project:
        return jsonify({"error": "Project not found"}), 404

    # Columns
    cursor.execute("SELECT * FROM columns WHERE project_id = ? ORDER BY position ASC", (project_id,))
    columns = [dict(c) for c in cursor.fetchall()]

    # Members
    cursor.execute("""
        SELECT u.id, u.name, u.email, u.avatar_url, u.role as global_role, pm.role as project_role
        FROM users u
        JOIN project_members pm ON u.id = pm.user_id
        WHERE pm.project_id = ?
    """, (project_id,))
    members = [dict(m) for m in cursor.fetchall()]

    res = dict(project)
    res['columns'] = columns
    res['members'] = members
    return jsonify(res)

@app.route('/api/projects/<int:project_id>', methods=['DELETE'])
@login_required
def delete_project(project_id):
    db = get_db()
    cursor = db.cursor()
    cursor.execute("DELETE FROM projects WHERE id = ?", (project_id,))
    db.commit()
    broadcast_ws_event("project:deleted", {"project_id": project_id})
    return jsonify({"success": True})

# --- COLUMNS ENDPOINTS ---
@app.route('/api/projects/<int:project_id>/columns', methods=['POST'])
@login_required
def add_column(project_id):
    data = request.json or {}
    title = data.get('title')
    if not title:
        return jsonify({"error": "Column title required"}), 400

    db = get_db()
    cursor = db.cursor()
    cursor.execute("SELECT MAX(position) as max_pos FROM columns WHERE project_id = ?", (project_id,))
    row = cursor.fetchone()
    next_pos = (row['max_pos'] + 1) if row and row['max_pos'] is not None else 0

    cursor.execute("INSERT INTO columns (project_id, title, position) VALUES (?, ?, ?)", (project_id, title, next_pos))
    db.commit()
    col_id = cursor.lastrowid

    broadcast_ws_event("column:created", {"project_id": project_id, "column": {"id": col_id, "title": title, "position": next_pos}}, target_project_id=project_id)
    return jsonify({"id": col_id, "project_id": project_id, "title": title, "position": next_pos})

@app.route('/api/columns/<int:column_id>', methods=['PUT'])
@login_required
def update_column(column_id):
    data = request.json or {}
    title = data.get('title')
    db = get_db()
    cursor = db.cursor()
    cursor.execute("UPDATE columns SET title = ? WHERE id = ?", (title, column_id))
    db.commit()
    cursor.execute("SELECT project_id FROM columns WHERE id = ?", (column_id,))
    col = cursor.fetchone()
    if col:
        broadcast_ws_event("column:updated", {"column_id": column_id, "title": title}, target_project_id=col['project_id'])
    return jsonify({"success": True})

@app.route('/api/columns/<int:column_id>', methods=['DELETE'])
@login_required
def delete_column(column_id):
    db = get_db()
    cursor = db.cursor()
    cursor.execute("SELECT project_id FROM columns WHERE id = ?", (column_id,))
    col = cursor.fetchone()
    cursor.execute("DELETE FROM columns WHERE id = ?", (column_id,))
    db.commit()
    if col:
        broadcast_ws_event("column:deleted", {"column_id": column_id}, target_project_id=col['project_id'])
    return jsonify({"success": True})

# --- TASKS ENDPOINTS ---
@app.route('/api/projects/<int:project_id>/tasks', methods=['GET'])
@login_required
def get_project_tasks(project_id):
    db = get_db()
    cursor = db.cursor()
    cursor.execute("""
        SELECT t.*, u.name as creator_name, u.avatar_url as creator_avatar
        FROM tasks t
        JOIN users u ON t.created_by = u.id
        WHERE t.project_id = ?
        ORDER BY t.position ASC
    """, (project_id,))
    tasks = [dict(row) for row in cursor.fetchall()]

    # Hydrate tasks with assignees, tags, subtasks, comments count
    for t in tasks:
        tid = t['id']
        # Assignees
        cursor.execute("""
            SELECT u.id, u.name, u.email, u.avatar_url
            FROM users u
            JOIN task_assignees ta ON u.id = ta.user_id
            WHERE ta.task_id = ?
        """, (tid,))
        t['assignees'] = [dict(a) for a in cursor.fetchall()]

        # Tags
        cursor.execute("SELECT id, tag_name, color FROM task_tags WHERE task_id = ?", (tid,))
        t['tags'] = [dict(tg) for tg in cursor.fetchall()]

        # Subtasks
        cursor.execute("SELECT id, title, completed FROM subtasks WHERE task_id = ?", (tid,))
        t['subtasks'] = [dict(st) for st in cursor.fetchall()]

        # Comment count
        cursor.execute("SELECT COUNT(*) as ccount FROM comments WHERE task_id = ?", (tid,))
        t['comment_count'] = cursor.fetchone()['ccount']

    return jsonify(tasks)

@app.route('/api/projects/<int:project_id>/tasks', methods=['POST'])
@login_required
def create_task(project_id):
    data = request.json or {}
    title = data.get('title')
    column_id = data.get('column_id')
    description = data.get('description', '')
    priority = data.get('priority', 'medium')
    due_date = data.get('due_date', '')
    assignee_ids = data.get('assignee_ids', [])
    tags = data.get('tags', []) # list of dicts {"tag_name": "...", "color": "..."}

    if not title or not column_id:
        return jsonify({"error": "Title and column_id required"}), 400

    db = get_db()
    cursor = db.cursor()

    cursor.execute("SELECT MAX(position) as max_pos FROM tasks WHERE column_id = ?", (column_id,))
    row = cursor.fetchone()
    next_pos = (row['max_pos'] + 1) if row and row['max_pos'] is not None else 0

    user_id = g.current_user['user_id']
    cursor.execute("""
        INSERT INTO tasks (column_id, project_id, title, description, priority, due_date, position, created_by)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
    """, (column_id, project_id, title, description, priority, due_date, next_pos, user_id))
    task_id = cursor.lastrowid

    # Assignees
    for aid in assignee_ids:
        cursor.execute("INSERT INTO task_assignees (task_id, user_id) VALUES (?, ?)", (task_id, aid))

    # Tags
    for tag in tags:
        cursor.execute("INSERT INTO task_tags (task_id, tag_name, color) VALUES (?, ?, ?)", (task_id, tag.get('tag_name'), tag.get('color', '#6366f1')))

    # Log activity
    cursor.execute(
        "INSERT INTO activity_logs (project_id, task_id, user_id, action, details) VALUES (?, ?, ?, ?, ?)",
        (project_id, task_id, user_id, "created_task", f"Created task '{title}'")
    )

    db.commit()

    broadcast_ws_event("task:created", {"project_id": project_id, "task_id": task_id}, target_project_id=project_id)

    return jsonify({"id": task_id, "project_id": project_id, "column_id": column_id, "title": title})

@app.route('/api/tasks/<int:task_id>', methods=['GET'])
@login_required
def get_task_detail(task_id):
    db = get_db()
    cursor = db.cursor()
    cursor.execute("""
        SELECT t.*, u.name as creator_name, u.avatar_url as creator_avatar, c.title as column_title
        FROM tasks t
        JOIN users u ON t.created_by = u.id
        JOIN columns c ON t.column_id = c.id
        WHERE t.id = ?
    """, (task_id,))
    task = cursor.fetchone()
    if not task:
        return jsonify({"error": "Task not found"}), 404

    res = dict(task)

    # Assignees
    cursor.execute("""
        SELECT u.id, u.name, u.email, u.avatar_url
        FROM users u
        JOIN task_assignees ta ON u.id = ta.user_id
        WHERE ta.task_id = ?
    """, (task_id,))
    res['assignees'] = [dict(a) for a in cursor.fetchall()]

    # Tags
    cursor.execute("SELECT id, tag_name, color FROM task_tags WHERE task_id = ?", (task_id,))
    res['tags'] = [dict(tg) for tg in cursor.fetchall()]

    # Subtasks
    cursor.execute("SELECT id, title, completed FROM subtasks WHERE task_id = ?", (task_id,))
    res['subtasks'] = [dict(st) for st in cursor.fetchall()]

    # Comments
    cursor.execute("""
        SELECT cm.*, u.name as user_name, u.avatar_url as user_avatar
        FROM comments cm
        JOIN users u ON cm.user_id = u.id
        WHERE cm.task_id = ?
        ORDER BY cm.created_at ASC
    """, (task_id,))
    res['comments'] = [dict(c) for c in cursor.fetchall()]

    # Activity Logs
    cursor.execute("""
        SELECT al.*, u.name as user_name, u.avatar_url as user_avatar
        FROM activity_logs al
        JOIN users u ON al.user_id = u.id
        WHERE al.task_id = ?
        ORDER BY al.created_at DESC
    """, (task_id,))
    res['activities'] = [dict(act) for act in cursor.fetchall()]

    return jsonify(res)

@app.route('/api/tasks/<int:task_id>', methods=['PUT'])
@login_required
def update_task(task_id):
    data = request.json or {}
    db = get_db()
    cursor = db.cursor()

    cursor.execute("SELECT project_id, title FROM tasks WHERE id = ?", (task_id,))
    task = cursor.fetchone()
    if not task:
        return jsonify({"error": "Task not found"}), 404

    project_id = task['project_id']
    title = data.get('title')
    description = data.get('description')
    priority = data.get('priority')
    due_date = data.get('due_date')
    column_id = data.get('column_id')

    if title is not None:
        cursor.execute("UPDATE tasks SET title = ? WHERE id = ?", (title, task_id))
    if description is not None:
        cursor.execute("UPDATE tasks SET description = ? WHERE id = ?", (description, task_id))
    if priority is not None:
        cursor.execute("UPDATE tasks SET priority = ? WHERE id = ?", (priority, task_id))
    if due_date is not None:
        cursor.execute("UPDATE tasks SET due_date = ? WHERE id = ?", (due_date, task_id))
    if column_id is not None:
        cursor.execute("UPDATE tasks SET column_id = ? WHERE id = ?", (column_id, task_id))

    if 'assignee_ids' in data:
        cursor.execute("DELETE FROM task_assignees WHERE task_id = ?", (task_id,))
        for aid in data['assignee_ids']:
            cursor.execute("INSERT INTO task_assignees (task_id, user_id) VALUES (?, ?)", (task_id, aid))

    # Log activity
    cursor.execute(
        "INSERT INTO activity_logs (project_id, task_id, user_id, action, details) VALUES (?, ?, ?, ?, ?)",
        (project_id, task_id, g.current_user['user_id'], "updated_task", f"Updated details for '{task['title']}'")
    )

    db.commit()

    broadcast_ws_event("task:updated", {"project_id": project_id, "task_id": task_id}, target_project_id=project_id)
    return jsonify({"success": True})

@app.route('/api/tasks/<int:task_id>/move', methods=['PUT'])
@login_required
def move_task(task_id):
    data = request.json or {}
    new_column_id = data.get('column_id')
    new_position = data.get('position', 0)

    db = get_db()
    cursor = db.cursor()

    cursor.execute("SELECT t.project_id, t.title, c.title as old_col_title FROM tasks t JOIN columns c ON t.column_id = c.id WHERE t.id = ?", (task_id,))
    task = cursor.fetchone()
    if not task:
        return jsonify({"error": "Task not found"}), 404

    project_id = task['project_id']

    cursor.execute("SELECT title FROM columns WHERE id = ?", (new_column_id,))
    new_col = cursor.fetchone()
    new_col_title = new_col['title'] if new_col else 'Column'

    cursor.execute("UPDATE tasks SET column_id = ?, position = ? WHERE id = ?", (new_column_id, new_position, task_id))

    # Log activity
    cursor.execute(
        "INSERT INTO activity_logs (project_id, task_id, user_id, action, details) VALUES (?, ?, ?, ?, ?)",
        (project_id, task_id, g.current_user['user_id'], "moved_task", f"Moved '{task['title']}' to {new_col_title}")
    )

    db.commit()

    broadcast_ws_event("task:moved", {
        "project_id": project_id,
        "task_id": task_id,
        "column_id": new_column_id,
        "position": new_position,
        "user_name": g.current_user['name'],
        "task_title": task['title'],
        "new_column": new_col_title
    }, target_project_id=project_id)

    return jsonify({"success": True})

@app.route('/api/tasks/<int:task_id>', methods=['DELETE'])
@login_required
def delete_task(task_id):
    db = get_db()
    cursor = db.cursor()
    cursor.execute("SELECT project_id, title FROM tasks WHERE id = ?", (task_id,))
    task = cursor.fetchone()
    if task:
        project_id = task['project_id']
        cursor.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
        cursor.execute(
            "INSERT INTO activity_logs (project_id, user_id, action, details) VALUES (?, ?, ?, ?)",
            (project_id, g.current_user['user_id'], "deleted_task", f"Deleted task '{task['title']}'")
        )
        db.commit()
        broadcast_ws_event("task:deleted", {"project_id": project_id, "task_id": task_id}, target_project_id=project_id)
    return jsonify({"success": True})

# --- SUBTASKS ENDPOINTS ---
@app.route('/api/tasks/<int:task_id>/subtasks', methods=['POST'])
@login_required
def add_subtask(task_id):
    data = request.json or {}
    title = data.get('title')
    if not title:
        return jsonify({"error": "Subtask title required"}), 400

    db = get_db()
    cursor = db.cursor()
    cursor.execute("INSERT INTO subtasks (task_id, title, completed) VALUES (?, ?, 0)", (task_id, title))
    db.commit()
    sub_id = cursor.lastrowid

    cursor.execute("SELECT project_id FROM tasks WHERE id = ?", (task_id,))
    t = cursor.fetchone()
    if t:
        broadcast_ws_event("task:updated", {"project_id": t['project_id'], "task_id": task_id}, target_project_id=t['project_id'])

    return jsonify({"id": sub_id, "task_id": task_id, "title": title, "completed": 0})

@app.route('/api/subtasks/<int:subtask_id>', methods=['PUT'])
@login_required
def update_subtask(subtask_id):
    data = request.json or {}
    completed = data.get('completed')

    db = get_db()
    cursor = db.cursor()
    cursor.execute("UPDATE subtasks SET completed = ? WHERE id = ?", (1 if completed else 0, subtask_id))
    db.commit()

    cursor.execute("SELECT task_id FROM subtasks WHERE id = ?", (subtask_id,))
    st = cursor.fetchone()
    if st:
        cursor.execute("SELECT project_id FROM tasks WHERE id = ?", (st['task_id'],))
        t = cursor.fetchone()
        if t:
            broadcast_ws_event("task:updated", {"project_id": t['project_id'], "task_id": st['task_id']}, target_project_id=t['project_id'])

    return jsonify({"success": True})

# --- COMMENTS ENDPOINTS ---
@app.route('/api/tasks/<int:task_id>/comments', methods=['POST'])
@login_required
def add_comment(task_id):
    data = request.json or {}
    content = data.get('content')
    if not content:
        return jsonify({"error": "Comment content required"}), 400

    user_id = g.current_user['user_id']
    user_name = g.current_user['name']

    db = get_db()
    cursor = db.cursor()
    cursor.execute("INSERT INTO comments (task_id, user_id, content) VALUES (?, ?, ?)", (task_id, user_id, content))
    comment_id = cursor.lastrowid

    cursor.execute("SELECT project_id, title FROM tasks WHERE id = ?", (task_id,))
    task = cursor.fetchone()
    project_id = task['project_id'] if task else None

    # Notify assignees
    if task:
        cursor.execute("SELECT user_id FROM task_assignees WHERE task_id = ? AND user_id != ?", (task_id, user_id))
        for assignee in cursor.fetchall():
            cursor.execute(
                "INSERT INTO notifications (user_id, title, message, link) VALUES (?, ?, ?, ?)",
                (assignee['user_id'], f"New comment on '{task['title']}'", f"{user_name}: {content[:50]}...", f"/task/{task_id}")
            )

    db.commit()

    comment_obj = {
        "id": comment_id,
        "task_id": task_id,
        "user_id": user_id,
        "user_name": user_name,
        "user_avatar": g.current_user.get('avatar_url'),
        "content": content,
        "created_at": datetime.datetime.utcnow().isoformat()
    }

    if project_id:
        broadcast_ws_event("comment:added", {
            "project_id": project_id,
            "task_id": task_id,
            "comment": comment_obj,
            "user_name": user_name,
            "task_title": task['title'] if task else ""
        }, target_project_id=project_id)

    return jsonify(comment_obj)

# --- NOTIFICATIONS ENDPOINTS ---
@app.route('/api/notifications', methods=['GET'])
@login_required
def get_notifications():
    db = get_db()
    cursor = db.cursor()
    cursor.execute("SELECT * FROM notifications WHERE user_id = ? ORDER BY created_at DESC LIMIT 20", (g.current_user['user_id'],))
    notes = [dict(n) for n in cursor.fetchall()]
    return jsonify(notes)

@app.route('/api/notifications/<int:notification_id>/read', methods=['POST'])
@login_required
def mark_notification_read(notification_id):
    db = get_db()
    cursor = db.cursor()
    cursor.execute("UPDATE notifications SET read = 1 WHERE id = ? AND user_id = ?", (notification_id, g.current_user['user_id']))
    db.commit()
    return jsonify({"success": True})

@app.route('/api/notifications/read-all', methods=['POST'])
@login_required
def mark_all_notifications_read():
    db = get_db()
    cursor = db.cursor()
    cursor.execute("UPDATE notifications SET read = 1 WHERE user_id = ?", (g.current_user['user_id'],))
    db.commit()
    return jsonify({"success": True})

# --- ANALYTICS ENDPOINT ---
@app.route('/api/projects/<int:project_id>/analytics', methods=['GET'])
@login_required
def get_project_analytics(project_id):
    db = get_db()
    cursor = db.cursor()

    # Column breakdown
    cursor.execute("""
        SELECT c.id, c.title, COUNT(t.id) as task_count
        FROM columns c
        LEFT JOIN tasks t ON c.id = t.column_id
        WHERE c.project_id = ?
        GROUP BY c.id
        ORDER BY c.position ASC
    """, (project_id,))
    cols_data = [dict(r) for r in cursor.fetchall()]

    # Priority breakdown
    cursor.execute("""
        SELECT priority, COUNT(*) as pcount
        FROM tasks
        WHERE project_id = ?
        GROUP BY priority
    """, (project_id,))
    priority_data = {r['priority']: r['pcount'] for r in cursor.fetchall()}

    # Recent activity
    cursor.execute("""
        SELECT al.*, u.name as user_name, u.avatar_url as user_avatar
        FROM activity_logs al
        JOIN users u ON al.user_id = u.id
        WHERE al.project_id = ?
        ORDER BY al.created_at DESC
        LIMIT 15
    """, (project_id,))
    activity_data = [dict(r) for r in cursor.fetchall()]

    total_tasks = sum(c['task_count'] for c in cols_data)
    completed_tasks = sum(c['task_count'] for c in cols_data if 'complete' in c['title'].lower() or 'done' in c['title'].lower())

    return jsonify({
        "total_tasks": total_tasks,
        "completed_tasks": completed_tasks,
        "completion_rate": round((completed_tasks / total_tasks * 100) if total_tasks > 0 else 0, 1),
        "columns_breakdown": cols_data,
        "priority_breakdown": priority_data,
        "recent_activity": activity_data
    })

if __name__ == '__main__':
    print("Starting FlowBoard Flask Web App on port 5001...")
    app.run(host='0.0.0.0', port=5001, debug=False, use_reloader=False)
