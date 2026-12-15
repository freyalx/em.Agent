import { createApp } from 'vue';
import { createPinia } from 'pinia';
import { createRouter, createWebHistory } from 'vue-router';
import { ApiError } from './api';
import App from './App.vue';
import Login from './pages/Login.vue';
import Home from './pages/Home.vue';
import Workspace from './pages/Workspace.vue';
import { useApp } from './store';
import './styles/style.css';
import './styles/workspace.css';
import './styles/steps.css';

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/login', component: Login },
    { path: '/', component: Home },
    { path: '/me', component: Home },
    { path: '/projects/:id/:step([1-5])', component: Workspace },
    { path: '/:pathMatch(.*)*', redirect: '/' },
  ],
});
const app = createApp(App);
app.use(createPinia());
const session = useApp();
let started = false;
router.beforeEach(async (to) => {
  if (!started) {
    started = true;
    try {
      await session.init();
    } catch (e) {
      if (!(e instanceof ApiError && e.status === 401)) session.fail(e);
    }
  }
  if (!session.user && to.path !== '/login') return '/login';
  if (session.user && to.path === '/login') return '/';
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
