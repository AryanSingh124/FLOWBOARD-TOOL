/* ==================== FLOWBOARD CLIENT APPLICATION ==================== */

const API_BASE = '/api';
const WS_PORT = 8081;

let state = {
  token: localStorage.getItem('flowboard_token') || null,
  currentUser: JSON.parse(localStorage.getItem('flowboard_user') || 'null'),
  currentProject: null,
  projects: [],
  columns: [],
  tasks: [],
  users: [],
  notifications: [],
  activeUsers: [],
  activeView: 'board',
  searchQuery: '',
  filterPriority: 'all',
  filterAssignee: 'all',
  activeTaskId: null
};

let ws = null;
let draggedTaskId = null;

// Initialize on page load
document.addEventListener('DOMContentLoaded', () => {
  lucide.createIcons();
  if (state.token && state.currentUser) {
    initDashboard();
  } else {
    showAuthView();
  }
});

// Helper: HTTP API Fetcher
async function apiRequest(endpoint, method = 'GET', body = null) {
  const headers = { 'Content-Type': 'application/json' };
  if (state.token) {
    headers['Authorization'] = `Bearer ${state.token}`;
  }
  const config = { method, headers };
  if (body) {
    config.body = JSON.stringify(body);
  }
  try {
    const res = await fetch(`${API_BASE}${endpoint}`, config);
    if (res.status === 401) {
      handleLogout();
      throw new Error('Unauthorized');
    }
    const data = await res.json();
    if (!res.ok) {
      throw new Error(data.error || 'Server error');
    }
    return data;
  } catch (err) {
    showToast(err.message, 'danger');
    throw err;
  }
}

// ==================== AUTHENTICATION ====================
function showAuthView() {
  document.getElementById('auth-container').classList.remove('hidden');
  document.getElementById('main-container').classList.add('hidden');
}

function switchAuthTab(tab) {
  const loginTab = document.getElementById('tab-login');
  const regTab = document.getElementById('tab-register');
  const loginForm = document.getElementById('login-form');
  const regForm = document.getElementById('register-form');

  if (tab === 'login') {
    loginTab.classList.add('active');
    regTab.classList.remove('active');
    loginForm.classList.remove('hidden');
    regForm.classList.add('hidden');
  } else {
    regTab.classList.add('active');
    loginTab.classList.remove('active');
    regForm.classList.remove('hidden');
    loginForm.classList.add('hidden');
  }
}

async function handleLogin(e) {
  e.preventDefault();
  const email = document.getElementById('login-email').value;
  const password = document.getElementById('login-password').value;
  try {
    const res = await apiRequest('/auth/login', 'POST', { email, password });
    setAuthSession(res.token, res.user);
  } catch (err) {}
}

async function handleRegister(e) {
  e.preventDefault();
  const name = document.getElementById('reg-name').value;
  const email = document.getElementById('reg-email').value;
  const password = document.getElementById('reg-password').value;
  const role = document.getElementById('reg-role').value;
  try {
    const res = await apiRequest('/auth/register', 'POST', { name, email, password, role });
    setAuthSession(res.token, res.user);
  } catch (err) {}
}

function quickLogin(email) {
  document.getElementById('login-email').value = email;
  document.getElementById('login-password').value = 'password123';
  handleLogin({ preventDefault: () => {} });
}

function setAuthSession(token, user) {
  state.token = token;
  state.currentUser = user;
  localStorage.setItem('flowboard_token', token);
  localStorage.setItem('flowboard_user', JSON.stringify(user));
  showToast(`Welcome back, ${user.name}!`, 'success');
  initDashboard();
}

function handleLogout() {
  state.token = null;
  state.currentUser = null;
  localStorage.removeItem('flowboard_token');
  localStorage.removeItem('flowboard_user');
  if (ws) ws.close();
  showAuthView();
}

// ==================== DASHBOARD INIT ====================
async function initDashboard() {
  document.getElementById('auth-container').classList.add('hidden');
  document.getElementById('main-container').classList.remove('hidden');

  document.getElementById('current-user-name').innerText = state.currentUser.name;
  document.getElementById('current-user-avatar').src = state.currentUser.avatar_url;
  document.getElementById('comment-user-avatar').src = state.currentUser.avatar_url;

  try {
    // Load Users & Projects
    const [users, projects] = await Promise.all([
      apiRequest('/users'),
      apiRequest('/projects')
    ]);

    state.users = users;
    state.projects = projects;

    populateAssigneesPickers();

    if (projects.length > 0) {
      await loadProject(projects[0].id);
    } else {
      document.getElementById('header-project-title').innerText = "No Projects";
      document.getElementById('header-project-desc').innerText = "Create a project to start managing tasks.";
    }

    // Load Notifications & Connect WebSocket
    loadNotifications();
    connectWebSocket();

    lucide.createIcons();
  } catch (err) {
    console.error("Dashboard init error:", err);
  }
}

// Populate Assignees Pickers in forms
function populateAssigneesPickers() {
  const newPicker = document.getElementById('new-task-assignees-picker');
  const detailPicker = document.getElementById('detail-assignees-list');
  const filterAssigneeSelect = document.getElementById('filter-assignee');

  newPicker.innerHTML = '';
  detailPicker.innerHTML = '';
  filterAssigneeSelect.innerHTML = '<option value="all">All Assignees</option>';

  state.users.forEach(u => {
    // New Task Modal Picker
    newPicker.innerHTML += `
      <label class="checkbox-pill">
        <input type="checkbox" name="assignee" value="${u.id}">
        <img src="${u.avatar_url}" class="avatar-sm">
        <span>${u.name}</span>
      </label>
    `;

    // Task Detail Modal Picker
    detailPicker.innerHTML += `
      <label class="checkbox-pill">
        <input type="checkbox" id="detail-assignee-${u.id}" onchange="saveTaskAssignees()">
        <img src="${u.avatar_url}" class="avatar-sm">
        <span>${u.name}</span>
      </label>
    `;

    // Filter dropdown
    filterAssigneeSelect.innerHTML += `<option value="${u.id}">${u.name}</option>`;
  });
}

// ==================== WEBSOCKET COLLABORATION ====================
function connectWebSocket() {
  if (ws) ws.close();
  const host = window.location.hostname || 'localhost';
  const wsUrl = `ws://${host}:${WS_PORT}`;

  ws = new WebSocket(wsUrl);

  ws.onopen = () => {
    console.log("Connected to FlowBoard WebSocket server");
    if (state.currentProject) {
      sendWsSubscribe();
    }
  };

  ws.onmessage = (event) => {
    try {
      const msg = JSON.parse(event.data);
      handleWsEvent(msg.event, msg.data);
    } catch (err) {
      console.error("WS Parse error:", err);
    }
  };

  ws.onclose = () => {
    console.log("WebSocket disconnected. Reconnecting in 3s...");
    setTimeout(connectWebSocket, 3000);
  };
}

function sendWsSubscribe() {
  if (ws && ws.readyState === WebSocket.OPEN) {
    ws.send(JSON.stringify({
      action: "subscribe",
      token: state.token,
      project_id: state.currentProject ? state.currentProject.id : null
    }));
  }
}

function handleWsEvent(event, data) {
  console.log("WS Event Received:", event, data);
  if (event === 'presence:update') {
    if (data.project_id === (state.currentProject ? state.currentProject.id : null)) {
      state.activeUsers = data.active_users || [];
      renderPresenceAvatars();
    }
  } else if (event === 'task:moved') {
    showToast(`⚡ ${data.user_name} moved '${data.task_title}' to ${data.new_column}`, 'info');
    refreshProjectTasks();
  } else if (event === 'task:created') {
    showToast(`⚡ New task added to project`, 'info');
    refreshProjectTasks();
  } else if (event === 'task:updated' || event === 'task:deleted' || event === 'column:created' || event === 'column:updated') {
    refreshProjectTasks();
    if (state.activeTaskId && event === 'task:updated') {
      openTaskDetail(state.activeTaskId, false);
    }
  } else if (event === 'comment:added') {
    showToast(`💬 ${data.user_name} commented on '${data.task_title}'`, 'info');
    if (state.activeTaskId === data.task_id) {
      openTaskDetail(state.activeTaskId, false);
    }
    loadNotifications();
  }
}

function renderPresenceAvatars() {
  const container = document.getElementById('presence-avatars');
  container.innerHTML = '';
  const uniqueUsers = [];
  const seen = new Set();
  state.activeUsers.forEach(u => {
    if (u.user_id && !seen.has(u.user_id)) {
      seen.add(u.user_id);
      uniqueUsers.push(u);
    }
  });

  uniqueUsers.forEach(u => {
    const fullUser = state.users.find(usr => usr.id === u.user_id);
    const avatar = fullUser ? fullUser.avatar_url : `https://api.dicebear.com/7.x/avataaars/svg?seed=${u.name}`;
    container.innerHTML += `<img src="${avatar}" title="${u.name} is currently online">`;
  });
}

// ==================== PROJECT MANAGEMENT ====================
async function loadProject(projectId) {
  try {
    const detail = await apiRequest(`/projects/${projectId}`);
    state.currentProject = detail;
    state.columns = detail.columns;

    document.getElementById('current-project-title').innerText = detail.name;
    document.getElementById('header-project-title').innerText = detail.name;
    document.getElementById('header-project-desc').innerText = detail.description || 'Workspace board';

    // Populate Column Select in New Task Modal
    const colSelect = document.getElementById('task-column-select');
    colSelect.innerHTML = '';
    detail.columns.forEach(c => {
      colSelect.innerHTML += `<option value="${c.id}">${c.title}</option>`;
    });

    renderProjectDropdownList();
    sendWsSubscribe();

    await refreshProjectTasks();
  } catch (err) {
    console.error("Failed to load project:", err);
  }
}

async function refreshProjectTasks() {
  if (!state.currentProject) return;
  const tasks = await apiRequest(`/projects/${state.currentProject.id}/tasks`);
  state.tasks = tasks;
  renderCurrentView();
}

function renderProjectDropdownList() {
  const list = document.getElementById('project-list-items');
  list.innerHTML = '';
  state.projects.forEach(p => {
    const activeClass = (state.currentProject && state.currentProject.id === p.id) ? 'active' : '';
    list.innerHTML += `
      <div class="dropdown-item ${activeClass}" onclick="selectProject(${p.id})">
        <span>${p.name}</span>
        <span class="column-count">${p.task_count || 0}</span>
      </div>
    `;
  });
}

function toggleProjectDropdown() {
  document.getElementById('project-dropdown-menu').classList.toggle('hidden');
}

function selectProject(pid) {
  document.getElementById('project-dropdown-menu').classList.add('hidden');
  loadProject(pid);
}

// ==================== VIEW SWITCHING & RENDERING ====================
function switchView(viewName) {
  state.activeView = viewName;
  document.getElementById('tab-board-view').classList.toggle('active', viewName === 'board');
  document.getElementById('tab-list-view').classList.toggle('active', viewName === 'list');
  document.getElementById('tab-analytics-view').classList.toggle('active', viewName === 'analytics');

  document.getElementById('view-board').classList.toggle('hidden', viewName !== 'board');
  document.getElementById('view-list').classList.toggle('hidden', viewName !== 'list');
  document.getElementById('view-analytics').classList.toggle('hidden', viewName !== 'analytics');

  renderCurrentView();
}

function renderCurrentView() {
  if (state.activeView === 'board') {
    renderBoardView();
  } else if (state.activeView === 'list') {
    renderListView();
  } else if (state.activeView === 'analytics') {
    renderAnalyticsView();
  }
}

function getFilteredTasks() {
  return state.tasks.filter(t => {
    // Priority filter
    if (state.filterPriority !== 'all' && t.priority !== state.filterPriority) return false;
    // Assignee filter
    if (state.filterAssignee !== 'all') {
      const isAssigned = t.assignees.some(a => a.id == state.filterAssignee);
      if (!isAssigned) return false;
    }
    // Search query filter
    if (state.searchQuery) {
      const query = state.searchQuery.toLowerCase();
      const matchTitle = t.title.toLowerCase().includes(query);
      const matchDesc = (t.description || '').toLowerCase().includes(query);
      const matchTag = t.tags.some(tg => tg.tag_name.toLowerCase().includes(query));
      if (!matchTitle && !matchDesc && !matchTag) return false;
    }
    return true;
  });
}

// ==================== KANBAN BOARD VIEW ====================
function renderBoardView() {
  const container = document.getElementById('kanban-columns-container');
  container.innerHTML = '';

  const filteredTasks = getFilteredTasks();

  state.columns.forEach(col => {
    const colTasks = filteredTasks.filter(t => t.column_id === col.id);

    const colEl = document.createElement('div');
    colEl.className = 'kanban-column';
    colEl.innerHTML = `
      <div class="column-header">
        <div class="column-title-group">
          <span class="column-title">${col.title}</span>
          <span class="column-count">${colTasks.length}</span>
        </div>
        <button class="icon-btn btn-sm" onclick="openNewTaskForColumn(${col.id})" title="Add Task">
          <i data-lucide="plus"></i>
        </button>
      </div>
      <div class="cards-container" id="col-cards-${col.id}" 
           ondragover="handleDragOver(event)" 
           ondragleave="handleDragLeave(event)" 
           ondrop="handleDrop(event, ${col.id})">
      </div>
    `;

    container.appendChild(colEl);

    const cardsBox = colEl.querySelector(`#col-cards-${col.id}`);
    colTasks.forEach(task => {
      cardsBox.appendChild(createTaskCardElement(task));
    });
  });

  lucide.createIcons();
}

function createTaskCardElement(task) {
  const card = document.createElement('div');
  card.className = 'task-card';
  card.draggable = true;
  card.id = `task-card-${task.id}`;

  card.addEventListener('dragstart', (e) => {
    draggedTaskId = task.id;
    card.style.opacity = '0.4';
  });

  card.addEventListener('dragend', (e) => {
    card.style.opacity = '1';
    draggedTaskId = null;
  });

  card.addEventListener('click', () => {
    openTaskDetail(task.id);
  });

  // Tag badges HTML
  const tagsHtml = task.tags.map(tg => `
    <span class="tag-badge" style="background:${tg.color}">${tg.tag_name}</span>
  `).join('');

  // Assignee avatars HTML
  const assigneesHtml = task.assignees.map(a => `
    <img src="${a.avatar_url}" title="${a.name}" class="avatar-sm">
  `).join('');

  // Subtask progress
  const subtasksCount = task.subtasks ? task.subtasks.length : 0;
  const completedSubtasks = task.subtasks ? task.subtasks.filter(st => st.completed).length : 0;

  card.innerHTML = `
    <div class="card-tags">${tagsHtml}</div>
    <div class="card-title">${escapeHtml(task.title)}</div>
    <div class="card-meta">
      <div class="meta-left">
        <span class="priority-pill ${task.priority}">${task.priority}</span>
        ${subtasksCount > 0 ? `
          <div class="meta-item" title="Subtasks">
            <i data-lucide="check-square" style="width:14px;"></i>
            <span>${completedSubtasks}/${subtasksCount}</span>
          </div>
        ` : ''}
        ${task.comment_count > 0 ? `
          <div class="meta-item" title="Comments">
            <i data-lucide="message-square" style="width:14px;"></i>
            <span>${task.comment_count}</span>
          </div>
        ` : ''}
      </div>
      <div class="avatar-stack">${assigneesHtml}</div>
    </div>
  `;

  return card;
}

// Drag and Drop Handlers
function handleDragOver(e) {
  e.preventDefault();
  e.currentTarget.classList.add('drag-over');
}
function handleDragLeave(e) {
  e.currentTarget.classList.remove('drag-over');
}

async function handleDrop(e, columnId) {
  e.preventDefault();
  e.currentTarget.classList.remove('drag-over');

  if (!draggedTaskId) return;

  const taskId = draggedTaskId;
  const task = state.tasks.find(t => t.id === taskId);
  if (!task || task.column_id === columnId) return;

  // Optimistic UI update
  task.column_id = columnId;
  renderBoardView();

  try {
    await apiRequest(`/tasks/${taskId}/move`, 'PUT', { column_id: columnId, position: 0 });
  } catch (err) {
    refreshProjectTasks();
  }
}

// ==================== LIST VIEW ====================
function renderListView() {
  const tbody = document.getElementById('list-table-body');
  tbody.innerHTML = '';

  const filteredTasks = getFilteredTasks();

  filteredTasks.forEach(task => {
    const col = state.columns.find(c => c.id === task.column_id);
    const colTitle = col ? col.title : 'Column';

    const assigneesHtml = task.assignees.map(a => `<img src="${a.avatar_url}" title="${a.name}" class="avatar-sm">`).join('');
    const subCount = task.subtasks ? `${task.subtasks.filter(s => s.completed).length}/${task.subtasks.length}` : '0/0';

    tbody.innerHTML += `
      <tr onclick="openTaskDetail(${task.id})" style="cursor:pointer;">
        <td><strong>${escapeHtml(task.title)}</strong></td>
        <td><span class="column-badge">${colTitle}</span></td>
        <td><span class="priority-pill ${task.priority}">${task.priority}</span></td>
        <td><div class="avatar-stack">${assigneesHtml}</div></td>
        <td>${task.due_date || '-'}</td>
        <td>${subCount}</td>
        <td><button class="btn btn-secondary btn-sm" onclick="event.stopPropagation(); openTaskDetail(${task.id})">Edit</button></td>
      </tr>
    `;
  });
}

// ==================== ANALYTICS VIEW ====================
async function renderAnalyticsView() {
  if (!state.currentProject) return;

  try {
    const analytics = await apiRequest(`/projects/${state.currentProject.id}/analytics`);

    document.getElementById('stat-total-tasks').innerText = analytics.total_tasks;
    document.getElementById('stat-completed-tasks').innerText = analytics.completed_tasks;
    document.getElementById('stat-completion-rate').innerText = `${analytics.completion_rate}%`;

    // Column progress bars
    const colProgressBox = document.getElementById('column-progress-bars');
    colProgressBox.innerHTML = '';
    analytics.columns_breakdown.forEach(c => {
      const pct = analytics.total_tasks > 0 ? Math.round((c.task_count / analytics.total_tasks) * 100) : 0;
      colProgressBox.innerHTML += `
        <div class="bar-row">
          <div class="bar-label">
            <span>${c.title}</span>
            <span>${c.task_count} tasks (${pct}%)</span>
          </div>
          <div class="bar-track">
            <div class="bar-fill" style="width: ${pct}%;"></div>
          </div>
        </div>
      `;
    });

    // Priority breakdown
    const priorityBox = document.getElementById('priority-breakdown-list');
    priorityBox.innerHTML = '';
    const priorities = ['urgent', 'high', 'medium', 'low'];
    priorities.forEach(p => {
      const count = analytics.priority_breakdown[p] || 0;
      priorityBox.innerHTML += `
        <div class="bar-row">
          <div class="bar-label">
            <span class="priority-pill ${p}">${p}</span>
            <span>${count} tasks</span>
          </div>
        </div>
      `;
    });

    // Recent activity audit feed
    const actFeed = document.getElementById('analytics-activity-feed');
    actFeed.innerHTML = '';
    analytics.recent_activity.forEach(act => {
      actFeed.innerHTML += `
        <div class="act-item">
          <img src="${act.user_avatar}" class="avatar-sm">
          <div>
            <strong>${act.user_name}</strong> ${act.details}
            <span class="comment-time">${formatDate(act.created_at)}</span>
          </div>
        </div>
      `;
    });

  } catch (err) {
    console.error("Analytics fetch error:", err);
  }
}

// ==================== TASK DETAIL MODAL ====================
async function openTaskDetail(taskId, showModal = true) {
  state.activeTaskId = taskId;
  try {
    const task = await apiRequest(`/tasks/${taskId}`);

    document.getElementById('detail-task-title').value = task.title;
    document.getElementById('detail-task-desc').value = task.description || '';
    document.getElementById('detail-column-badge').innerText = task.column_title;
    document.getElementById('detail-priority-select').value = task.priority;
    document.getElementById('detail-due-date').value = task.due_date || '';
    document.getElementById('detail-creator-name').innerText = task.creator_name;
    document.getElementById('detail-creator-avatar').src = task.creator_avatar;

    // Populate Column Select
    const colSelect = document.getElementById('detail-column-select');
    colSelect.innerHTML = '';
    state.columns.forEach(c => {
      colSelect.innerHTML += `<option value="${c.id}" ${c.id === task.column_id ? 'selected' : ''}>${c.title}</option>`;
    });

    // Check assignees checkboxes
    state.users.forEach(u => {
      const cb = document.getElementById(`detail-assignee-${u.id}`);
      if (cb) {
        cb.checked = task.assignees.some(a => a.id === u.id);
      }
    });

    // Render Subtasks
    renderSubtasksList(task.subtasks || []);

    // Render Comments
    renderCommentsList(task.comments || []);

    // Render Activity
    renderActivityLog(task.activities || []);

    if (showModal) {
      document.getElementById('modal-task-detail').classList.remove('hidden');
    }
    lucide.createIcons();
  } catch (err) {
    console.error("Task detail error:", err);
  }
}

function renderSubtasksList(subtasks) {
  const container = document.getElementById('subtasks-list');
  container.innerHTML = '';

  const completed = subtasks.filter(s => s.completed).length;
  const total = subtasks.length;
  const pct = total > 0 ? Math.round((completed / total) * 100) : 0;

  document.getElementById('subtask-progress-text').innerText = `${completed}/${total}`;
  document.getElementById('subtask-progress-fill').style.width = `${pct}%`;

  subtasks.forEach(st => {
    container.innerHTML += `
      <div class="subtask-item ${st.completed ? 'done' : ''}">
        <input type="checkbox" ${st.completed ? 'checked' : ''} onchange="toggleSubtask(${st.id}, this.checked)">
        <span>${escapeHtml(st.title)}</span>
      </div>
    `;
  });
}

async function handleAddSubtask(e) {
  e.preventDefault();
  const input = document.getElementById('new-subtask-input');
  const title = input.value.trim();
  if (!title || !state.activeTaskId) return;

  try {
    await apiRequest(`/tasks/${state.activeTaskId}/subtasks`, 'POST', { title });
    input.value = '';
    openTaskDetail(state.activeTaskId, false);
    refreshProjectTasks();
  } catch (err) {}
}

async function toggleSubtask(subtaskId, completed) {
  try {
    await apiRequest(`/subtasks/${subtaskId}`, 'PUT', { completed });
    openTaskDetail(state.activeTaskId, false);
    refreshProjectTasks();
  } catch (err) {}
}

function renderCommentsList(comments) {
  const container = document.getElementById('comments-thread');
  container.innerHTML = '';
  comments.forEach(c => {
    container.innerHTML += `
      <div class="comment-card">
        <img src="${c.user_avatar}" class="avatar-sm">
        <div class="comment-body">
          <div>
            <h5>${c.user_name} <span class="comment-time">${formatDate(c.created_at)}</span></h5>
          </div>
          <p>${escapeHtml(c.content)}</p>
        </div>
      </div>
    `;
  });
}

async function handlePostComment(e) {
  e.preventDefault();
  const input = document.getElementById('new-comment-input');
  const content = input.value.trim();
  if (!content || !state.activeTaskId) return;

  try {
    await apiRequest(`/tasks/${state.activeTaskId}/comments`, 'POST', { content });
    input.value = '';
    openTaskDetail(state.activeTaskId, false);
    refreshProjectTasks();
  } catch (err) {}
}

function renderActivityLog(activities) {
  const container = document.getElementById('detail-activity-log');
  container.innerHTML = '';
  activities.forEach(act => {
    container.innerHTML += `
      <div class="act-item">
        <img src="${act.user_avatar}" class="avatar-sm">
        <div>
          <strong>${act.user_name}</strong> ${act.details}
          <div class="comment-time">${formatDate(act.created_at)}</div>
        </div>
      </div>
    `;
  });
}

// Inline Editing Handlers in Task Modal
async function saveTaskTitle() {
  const newTitle = document.getElementById('detail-task-title').value;
  if (state.activeTaskId && newTitle) {
    await apiRequest(`/tasks/${state.activeTaskId}`, 'PUT', { title: newTitle });
    refreshProjectTasks();
  }
}
async function saveTaskDescription() {
  const newDesc = document.getElementById('detail-task-desc').value;
  if (state.activeTaskId) {
    await apiRequest(`/tasks/${state.activeTaskId}`, 'PUT', { description: newDesc });
  }
}
async function saveTaskColumn() {
  const colId = document.getElementById('detail-column-select').value;
  if (state.activeTaskId && colId) {
    await apiRequest(`/tasks/${state.activeTaskId}/move`, 'PUT', { column_id: parseInt(colId), position: 0 });
    openTaskDetail(state.activeTaskId, false);
    refreshProjectTasks();
  }
}
async function saveTaskPriority() {
  const priority = document.getElementById('detail-priority-select').value;
  if (state.activeTaskId && priority) {
    await apiRequest(`/tasks/${state.activeTaskId}`, 'PUT', { priority });
    refreshProjectTasks();
  }
}
async function saveTaskDueDate() {
  const dueDate = document.getElementById('detail-due-date').value;
  if (state.activeTaskId) {
    await apiRequest(`/tasks/${state.activeTaskId}`, 'PUT', { due_date: dueDate });
    refreshProjectTasks();
  }
}
async function saveTaskAssignees() {
  if (!state.activeTaskId) return;
  const selectedIds = [];
  state.users.forEach(u => {
    const cb = document.getElementById(`detail-assignee-${u.id}`);
    if (cb && cb.checked) selectedIds.push(u.id);
  });
  await apiRequest(`/tasks/${state.activeTaskId}`, 'PUT', { assignee_ids: selectedIds });
  refreshProjectTasks();
}
async function deleteCurrentTask() {
  if (!state.activeTaskId || !confirm("Are you sure you want to delete this task?")) return;
  try {
    await apiRequest(`/tasks/${state.activeTaskId}`, 'DELETE');
    closeModal('modal-task-detail');
    refreshProjectTasks();
  } catch (err) {}
}

// ==================== NEW TASK / COLUMN / PROJECT MODALS ====================
function openNewProjectModal() {
  document.getElementById('modal-project').classList.remove('hidden');
}
async function handleCreateProject(e) {
  e.preventDefault();
  const name = document.getElementById('proj-name').value;
  const description = document.getElementById('proj-desc').value;

  try {
    const res = await apiRequest('/projects', 'POST', { name, description });
    closeModal('modal-project');
    state.projects.unshift(res);
    await loadProject(res.id);
    showToast("New project created!", "success");
  } catch (err) {}
}

function openAddColumnModal() {
  document.getElementById('modal-column').classList.remove('hidden');
}
async function handleCreateColumn(e) {
  e.preventDefault();
  const title = document.getElementById('col-title').value;
  if (!state.currentProject) return;

  try {
    await apiRequest(`/projects/${state.currentProject.id}/columns`, 'POST', { title });
    closeModal('modal-column');
    await loadProject(state.currentProject.id);
    showToast("Column added", "success");
  } catch (err) {}
}

function openNewTaskModal() {
  document.getElementById('modal-new-task').classList.remove('hidden');
}
function openNewTaskForColumn(colId) {
  document.getElementById('task-column-select').value = colId;
  openNewTaskModal();
}

async function handleCreateTask(e) {
  e.preventDefault();
  const title = document.getElementById('task-title').value;
  const column_id = parseInt(document.getElementById('task-column-select').value);
  const priority = document.getElementById('task-priority-select').value;
  const due_date = document.getElementById('task-due-date').value;
  const description = document.getElementById('task-description').value;

  const assignee_ids = [];
  document.querySelectorAll('input[name="assignee"]:checked').forEach(cb => {
    assignee_ids.push(parseInt(cb.value));
  });

  try {
    await apiRequest(`/projects/${state.currentProject.id}/tasks`, 'POST', {
      title, column_id, priority, due_date, description, assignee_ids
    });
    closeModal('modal-new-task');
    refreshProjectTasks();
    showToast("Task created!", "success");
  } catch (err) {}
}

// Modal Helpers
function closeModal(modalId) {
  document.getElementById(modalId).classList.add('hidden');
  if (modalId === 'modal-task-detail') {
    state.activeTaskId = null;
  }
}
function closeModalOnOverlay(e, modalId) {
  if (e.target.id === modalId) closeModal(modalId);
}

// ==================== SEARCH & FILTERS ====================
function handleSearch(val) {
  state.searchQuery = val;
  renderCurrentView();
}
function applyFilters() {
  state.filterPriority = document.getElementById('filter-priority').value;
  state.filterAssignee = document.getElementById('filter-assignee').value;
  renderCurrentView();
}

// ==================== NOTIFICATIONS ====================
async function loadNotifications() {
  try {
    const notes = await apiRequest('/notifications');
    state.notifications = notes;
    const unread = notes.filter(n => !n.read).length;

    const badge = document.getElementById('notif-badge');
    if (unread > 0) {
      badge.innerText = unread;
      badge.classList.remove('hidden');
    } else {
      badge.classList.add('hidden');
    }

    const list = document.getElementById('notification-list');
    list.innerHTML = '';
    notes.forEach(n => {
      list.innerHTML += `
        <div class="notification-item ${n.read ? '' : 'unread'}" onclick="markNotificationRead(${n.id})">
          <h5>${n.title}</h5>
          <p>${n.message}</p>
        </div>
      `;
    });
  } catch (err) {}
}

function toggleNotifications() {
  document.getElementById('notification-popover').classList.toggle('hidden');
}

async function markNotificationRead(id) {
  await apiRequest(`/notifications/${id}/read`, 'POST');
  loadNotifications();
}
async function markAllNotificationsRead() {
  await apiRequest('/notifications/read-all', 'POST');
  loadNotifications();
}

// ==================== UTILS ====================
function showToast(message, type = 'info') {
  const container = document.getElementById('toast-container');
  const toast = document.createElement('div');
  toast.className = `toast toast-${type}`;
  toast.innerHTML = `<span>${escapeHtml(message)}</span>`;
  container.appendChild(toast);
  setTimeout(() => {
    toast.remove();
  }, 4000);
}

function escapeHtml(str) {
  if (!str) return '';
  return str.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
}

function formatDate(isoStr) {
  if (!isoStr) return '';
  const d = new Date(isoStr);
  return d.toLocaleDateString() + ' ' + d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
}
