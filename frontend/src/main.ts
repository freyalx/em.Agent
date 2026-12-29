import { createApp } from 'vue';
import { createPinia } from 'pinia';
import { createRouter, createWebHistory, stringifyQuery } from 'vue-router';
import { ApiError, retryDatabaseRead } from './api';
import App from './App.vue';
import { afterLogin } from './domain/navigation';
import { readTheme } from './domain/theme';
import Login from './pages/Login.vue';
import Home from './pages/Home.vue';
import Workspace from './pages/Workspace.vue';
import { useApp } from './store';
import './styles/themes.css';
import './styles/style.css';
import './styles/workspace.css';
import './styles/steps.css';

const router = createRouter({
  history: createWebHistory(),
  stringifyQuery: (query) => {
    const encoded = stringifyQuery(query);
    return query?.redirect ? encoded.replaceAll('/', '%2F') : encoded;
  },
  scrollBehavior(to, from) {
    if (to.path === '/' || from.path === '/') return { top: 0 };
  },
  routes: [
    { path: '/', component: () => import('./pages/Landing.vue') },
    { path: '/login', component: Login },
    { path: '/workbench', component: Home },
    { path: '/me', component: Home },
    { path: '/projects/:id/:step([1-5])', component: Workspace },
    { path: '/:pathMatch(.*)*', redirect: '/' },
  ],
});
const app = createApp(App);
app.use(createPinia());
const session = useApp();
session.setTheme(readTheme());
document.documentElement.style.removeProperty('background-color');
let started = false;
router.beforeEach(async (to) => {
  if (!started) {
    let retrying = false;
    try {
      await retryDatabaseRead(session.init, (message) => {
        retrying = true;
        session.tell(message, true);
      });
    } catch (e) {
      if (!(e instanceof ApiError && e.status === 401)) {
        retrying = false;
        session.fail(e);
      }
    }
    if (retrying) session.notice = '';
    started = true;
  }
  const isPublic = to.path === '/' || to.path === '/login';
  if (!session.user && !isPublic) return { path: '/login', query: { redirect: to.fullPath } };
  if (session.user && to.path === '/login') return afterLogin(to.query);
});
window.addEventListener('expired', () => {
  if (session.user) {
    session.user = null;
    session.projects = [];
    void router.replace('/login');
  }
});
app.config.errorHandler = (e) => session.fail(e);
app.use(router).mount('#app');
