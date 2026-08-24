import urllib.request
import json

BASE = "http://127.0.0.1:5001/api"

def request(path, method="GET", data=None, token=None):
    url = f"{BASE}{path}"
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    body = json.dumps(data).encode('utf-8') if data else None
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    with urllib.request.urlopen(req) as res:
        return json.loads(res.read().decode('utf-8'))

def run_tests():
    print("--- 1. Testing Login ---")
    res = request("/auth/login", "POST", {"email": "alex@flowboard.dev", "password": "password123"})
    token = res["token"]
    user = res["user"]
    print(f"Logged in as: {user['name']} ({user['role']})")

    print("\n--- 2. Fetching Projects ---")
    projects = request("/projects", token=token)
    print(f"Found {len(projects)} projects: {[p['name'] for p in projects]}")
    proj1_id = projects[0]["id"]

    print("\n--- 3. Fetching Tasks ---")
    tasks = request(f"/projects/{proj1_id}/tasks", token=token)
    print(f"Project '{projects[0]['name']}' has {len(tasks)} tasks:")
    for t in tasks:
        print(f"  - [{t['priority'].upper()}] {t['title']} (Assignees: {[a['name'] for a in t['assignees']]})")

    print("\n--- 4. Creating a New Task ---")
    col_id = tasks[0]["column_id"]
    new_task = request(f"/projects/{proj1_id}/tasks", "POST", {
        "title": "Automated E2E Test Task",
        "column_id": col_id,
        "description": "Created during automated verification test.",
        "priority": "high",
        "due_date": "2026-09-05",
        "assignee_ids": [user["id"]]
    }, token=token)
    print(f"Created task ID: {new_task['id']}")

    print("\n--- 5. Adding Subtask & Comment ---")
    task_id = new_task["id"]
    sub = request(f"/tasks/{task_id}/subtasks", "POST", {"title": "Verify API response"}, token=token)
    print(f"Added subtask: {sub['title']}")

    comment = request(f"/tasks/{task_id}/comments", "POST", {"content": "Automated test comment posted successfully!"}, token=token)
    print(f"Posted comment: '{comment['content']}' by {comment['user_name']}")

    print("\n--- 6. Moving Task to Another Column ---")
    request(f"/tasks/{task_id}/move", "PUT", {"column_id": col_id + 1, "position": 0}, token=token)
    print("Moved task across column.")

    print("\n--- 7. Fetching Analytics ---")
    analytics = request(f"/projects/{proj1_id}/analytics", token=token)
    print(f"Analytics summary - Total tasks: {analytics['total_tasks']}, Completed: {analytics['completed_tasks']}, Completion rate: {analytics['completion_rate']}%")

    print("\n✅ All automated backend and API tests PASSED successfully!")

if __name__ == '__main__':
    run_tests()
