import { createRouter, createWebHistory } from 'vue-router'

import Overview from '@/views/Overview.vue'
import CrossLinks from '@/views/CrossLinks.vue'
import WorkbenchView from '@/views/WorkbenchView.vue'
import GapRelayBoard from '@/views/GapRelayBoard.vue'
import GapRelayDetail from '@/views/GapRelayDetail.vue'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', name: 'overview', component: Overview },
    { path: '/cross-links', name: 'crossLinks', component: CrossLinks },
    { path: '/gap-relay', name: 'gapRelayBoard', component: GapRelayBoard },
    { path: '/gap-relay/:gapId', name: 'gapRelayDetail', component: GapRelayDetail },
    { path: '/:moduleKey', name: 'module', component: WorkbenchView, props: true },
  ],
})

export default router
