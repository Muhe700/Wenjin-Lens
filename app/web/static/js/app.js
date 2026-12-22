/**
 * ============================================================================
 * Wenjin-Lens (文津·选刊助手) — 前端核心应用调度器 (Application Bootstrap)
 * 职责：组装 Vue 3 响应式上下文，协调各业务领域模块：
 *   - WenjinSearchModule (js/modules/search.js)   选刊检索、联想与联网查证
 *   - WenjinFilterModule (js/modules/filter.js)   智能多维筛选与分页
 *   - WenjinTrackModule  (js/modules/track.js)    决策台账与多用户隔离
 *   - WenjinCatalogModule (js/modules/catalog.js) 官方目录与权威索引全景定位
 *   以及 WenjinAPI、WenjinTheme、WenjinFormatters、WenjinCatalogChart、WenjinComparison。
 * ============================================================================
 */

(function (window) {
  'use strict';

  const { createApp, ref, reactive, computed, onMounted, watch } = Vue;
  const { ElMessage } = ElementPlus;

  const app = createApp({
    setup() {
      // 1. 核心导航、主题与统计状态
      const activeTab = ref('search');
      const isDark = ref(window.WenjinTheme.isDark());
      const stats = reactive({
        catalog_journals: 136,
        chinese_core_count: 0,
        cas_warning_count: 0,
        track_records: 0
      });

      // 多维对比矩阵状态
      const comparisonList = ref(window.WenjinComparison.getList());
      const comparisonDialogVisible = ref(false);

      // 进站免责声明弹框状态
      const DISCLAIMER_STORAGE_KEY = 'wenjin_disclaimer_dismissed_v1';
      const disclaimerDialogVisible = ref(false);
      const disclaimerDontShowAgain = ref(false);
      const confirmDisclaimer = () => {
        if (disclaimerDontShowAgain.value) {
          try {
            localStorage.setItem(DISCLAIMER_STORAGE_KEY, 'true');
          } catch (e) {
            console.warn('[App] 无法写入免责声明确认状态:', e);
          }
        }
        disclaimerDialogVisible.value = false;
      };

      // 定级流程、数据来源与运行日志弹框状态（方案一：收进二级弹窗）
      const methodologyDialogVisible = ref(false);
      const methodologyTab = ref('flow');
      const runtimeLogs = ref([]);
      const runtimeLogSummary = ref({ total: 0, error_count: 0, warning_count: 0, avg_ms: 0 });
      const runtimeLogsLoading = ref(false);
      const runtimeLogLevel = ref('all');
      const runtimeLogKeyword = ref('');

      const loadRuntimeLogs = async () => {
        runtimeLogsLoading.value = true;
        try {
          const data = await window.WenjinAPI.getLogs({
            level: runtimeLogLevel.value,
            q: runtimeLogKeyword.value.trim(),
            limit: 120,
          });
          runtimeLogs.value = Array.isArray(data.items) ? data.items : [];
          runtimeLogSummary.value = data.summary || { total: 0, error_count: 0, warning_count: 0, avg_ms: 0 };
        } catch (err) {
          ElMessage.error(`读取运行日志失败：${err.message || err}`);
        } finally {
          runtimeLogsLoading.value = false;
        }
      };

      const handleClearRuntimeLogs = async () => {
        try {
          await window.WenjinAPI.clearLogs();
          ElMessage.success('运行日志已清空');
          await loadRuntimeLogs();
        } catch (err) {
          ElMessage.error(`清空日志失败：${err.message || err}`);
        }
      };

      // 意见反馈状态
      const feedbackList = ref([]);
      const feedbackSummary = ref({ total: 0, open_count: 0, done_count: 0 });
      const feedbackLoading = ref(false);
      const feedbackSubmitting = ref(false);
      const feedbackForm = reactive({
        category: 'ui',
        content: '',
        contact: ''
      });

      const loadFeedback = async () => {
        feedbackLoading.value = true;
        try {
          const data = await window.WenjinAPI.getFeedback({ limit: 100 });
          feedbackList.value = Array.isArray(data.items) ? data.items : [];
          feedbackSummary.value = data.summary || { total: 0, open_count: 0, done_count: 0 };
        } catch (err) {
          ElMessage.error(`读取意见反馈失败：${err.message || err}`);
        } finally {
          feedbackLoading.value = false;
        }
      };

      const handleSubmitFeedback = async () => {
        const text = (feedbackForm.content || '').trim();
        if (!text) {
          ElMessage.warning('请先填写反馈内容');
          return;
        }
        feedbackSubmitting.value = true;
        try {
          const parts = [`tab=${activeTab.value}`, `w=${window.innerWidth}x${window.innerHeight}`];
          if (searchModule && searchModule.currentJournal && searchModule.currentJournal.value && searchModule.currentJournal.value.name) {
            parts.push(`journal=${searchModule.currentJournal.value.name}`);
          }
          await window.WenjinAPI.submitFeedback({
            category: feedbackForm.category,
            content: text,
            contact: (feedbackForm.contact || '').trim(),
            page_context: parts.join(' | ')
          });
          feedbackForm.content = '';
          ElMessage.success('反馈已提交');
          await loadFeedback();
        } catch (err) {
          ElMessage.error(`提交反馈失败：${err.message || err}`);
        } finally {
          feedbackSubmitting.value = false;
        }
      };

      const handleToggleFeedbackStatus = async (item) => {
        const nextStatus = item.status === 'done' ? 'open' : 'done';
        try {
          await window.WenjinAPI.updateFeedbackStatus(item.id, nextStatus);
          await loadFeedback();
        } catch (err) {
          ElMessage.error(`更新状态失败：${err.message || err}`);
        }
      };

      const handleDeleteFeedback = async (item) => {
        try {
          await window.WenjinAPI.deleteFeedback(item.id);
          await loadFeedback();
        } catch (err) {
          ElMessage.error(`删除失败：${err.message || err}`);
        }
      };

      const openMethodology = (tab = 'flow') => {
        methodologyTab.value = tab || 'flow';
        methodologyDialogVisible.value = true;
        if (methodologyTab.value === 'logs') {
          loadRuntimeLogs();
        } else if (methodologyTab.value === 'feedback') {
          loadFeedback();
        }
      };

      watch(methodologyTab, (val) => {
        if (!methodologyDialogVisible.value) return;
        if (val === 'logs') {
          loadRuntimeLogs();
        } else if (val === 'feedback') {
          loadFeedback();
        }
      });

      // 通用防抖工具函数
      const debounce = (fn, delay = 250) => {
        let timer = null;
        return (...args) => {
          if (timer) clearTimeout(timer);
          timer = setTimeout(() => fn(...args), delay);
        };
      };

      // 统计概览加载
      const fetchStats = async () => {
        try {
          const data = await window.WenjinAPI.getStats();
          Object.assign(stats, data);
        } catch (e) {
          console.warn('[App] 统计数据读取异常:', e);
        }
      };

      // 2. 组装领域业务模块
      const filterModule = window.WenjinFilterModule.create({ debounce });
      const trackModule = window.WenjinTrackModule.create({ fetchStats });
      const searchModule = window.WenjinSearchModule.create({
        activeTab,
        debounce,
        fetchStats,
        loadTrackRecords: trackModule.loadTrackRecords
      });
      const catalogModule = window.WenjinCatalogModule.create({
        activeTab,
        isDark,
        currentJournal: searchModule.currentJournal,
        searchQuery: searchModule.searchQuery,
        handleSearch: searchModule.handleSearch
      });

      // 3. 主题切换与图表联动
      const toggleTheme = () => {
        isDark.value = window.WenjinTheme.toggle();
        ElMessage.info(`已切换至${isDark.value ? '深墨雅夜' : '宣纸温润'}学术模式`);
        if (catalogModule.catalogCategories.value && catalogModule.catalogCategories.value.length) {
          window.WenjinCatalogChart.render(
            'catalogChartCanvas',
            catalogModule.catalogCategories.value,
            isDark.value
          );
        }
      };

      // 4. 多维横向对比管理
      const addToComparison = (journalData) => {
        if (!journalData) return;
        const res = window.WenjinComparison.add(journalData);
        comparisonList.value = window.WenjinComparison.getList();

        if (res.success) {
          ElMessage.success(`已将《${journalData.name}》加入对比列表`);
        } else {
          ElMessage.warning(res.reason);
          comparisonDialogVisible.value = true;
        }
      };

      const removeFromComparison = (index) => {
        window.WenjinComparison.remove(index);
        comparisonList.value = window.WenjinComparison.getList();
      };

      // 5. 生命周期钩子
      onMounted(() => {
        window.WenjinTheme.init();
        try {
          if (localStorage.getItem(DISCLAIMER_STORAGE_KEY) !== 'true') {
            disclaimerDialogVisible.value = true;
          }
        } catch (e) {
          disclaimerDialogVisible.value = true;
        }
        fetchStats();
        filterModule.loadFilterRecords();
        trackModule.loadTrackRecords();
        catalogModule.loadCatalog();
        catalogModule.fetchCasCategories();

        // 异步空闲加载全量索引库，避免阻塞首屏渲染与检索
        setTimeout(() => {
          catalogModule.loadAllIndexes();
        }, 150);

        // 支持 URL 路由参数驱动自动化与外链直达
        const params = new URLSearchParams(window.location.search);
        const queryJournal = params.get('q');
        const themeParam = params.get('theme');

        if (themeParam === 'dark' && !isDark.value) {
          toggleTheme();
        } else if (themeParam === 'light' && isDark.value) {
          toggleTheme();
        }

        if (queryJournal) {
          searchModule.searchQuery.value = decodeURIComponent(queryJournal);
          searchModule.handleSearch({ pushHistory: false });
        }

        // 点击搜索区域外部时收起模糊联想下拉
        document.addEventListener('click', (evt) => {
          if (searchModule.searchHeroRef.value && !searchModule.searchHeroRef.value.contains(evt.target)) {
            searchModule.closeSuggestions();
          }
        });

        // 响应浏览器前进/后退按钮，保持详情页与检索页层级切换同步
        window.addEventListener('popstate', () => {
          const p = new URLSearchParams(window.location.search);
          const qParam = p.get('q');
          if (qParam) {
            searchModule.searchQuery.value = decodeURIComponent(qParam);
            activeTab.value = 'search';
            searchModule.handleSearch({ pushHistory: false });
          } else {
            searchModule.currentJournal.value = null;
          }
        });
      });

      return {
        // 全局状态与工具
        activeTab,
        isDark,
        stats,
        comparisonList,
        comparisonDialogVisible,
        disclaimerDialogVisible,
        disclaimerDontShowAgain,
        confirmDisclaimer,
        methodologyDialogVisible,
        methodologyTab,
        openMethodology,
        runtimeLogs,
        runtimeLogSummary,
        runtimeLogsLoading,
        runtimeLogLevel,
        runtimeLogKeyword,
        loadRuntimeLogs,
        handleClearRuntimeLogs,
        feedbackList,
        feedbackSummary,
        feedbackLoading,
        feedbackSubmitting,
        feedbackForm,
        loadFeedback,
        handleSubmitFeedback,
        handleToggleFeedbackStatus,
        handleDeleteFeedback,
        toggleTheme,
        addToComparison,
        removeFromComparison,
        openDocs: () => window.open(`${window.WenjinAPI.baseURL || ''}/docs`, '_blank'),
        exportUrl: computed(() => window.WenjinAPI.getExportTrackUrl(trackModule.currentUserId.value)),

        // 展开各领域模块的状态与方法
        ...searchModule,
        ...filterModule,
        ...trackModule,
        ...catalogModule,

        // 格式化与渲染适配器 (安全取值器)
        getLevelTagType: window.WenjinFormatters.getLevelTagType,
        getLevelTagTypeFromLabel: window.WenjinFormatters.getLevelTagTypeFromLabel,
        getIssnCnDisplay: window.WenjinFormatters.getIssnCnDisplay,
        getScoreDisplay: window.WenjinFormatters.getScoreDisplay,
        getKnownIndexes: window.WenjinFormatters.getKnownIndexes,
        getPublisher: window.WenjinFormatters.getPublisher,
        getLevelLabel: window.WenjinFormatters.getLevelLabel,
        getLevelCode: window.WenjinFormatters.getLevelCode,
        getReasons: window.WenjinFormatters.getReasons,
        getConfidence: window.WenjinFormatters.getConfidence,
        getDoubtReasons: window.WenjinFormatters.getDoubtReasons,
        getConditions: window.WenjinFormatters.getConditions,
        getReferenceTags: window.WenjinFormatters.getReferenceTags,
        getReferenceMetrics: window.WenjinFormatters.getReferenceMetrics,
        getWosStatusAlert: window.WenjinFormatters.getWosStatusAlert,
        getLevelAlertType: window.WenjinFormatters.getLevelAlertType,
        getIndexTabForTag: window.WenjinFormatters.getIndexTabForTag,
        getWarningRiskTagType: window.WenjinFormatters.getWarningRiskTagType,
        isUpgraded: window.WenjinFormatters.isUpgraded,
        isWarned: window.WenjinFormatters.isWarned,
        getWarningDetail: window.WenjinFormatters.getWarningDetail,
        getIndexesVerified: window.WenjinFormatters.getIndexesVerified,
        getIndexesNote: window.WenjinFormatters.getIndexesNote,
        getImpactNote: window.WenjinFormatters.getImpactNote,
        getEditorName: window.WenjinFormatters.getEditorName,
        getEditorAffiliation: window.WenjinFormatters.getEditorAffiliation,
        getScope: window.WenjinFormatters.getScope,
        getReviewCycle: window.WenjinFormatters.getReviewCycle,
        getPublicationMode: window.WenjinFormatters.getPublicationMode,
        getApcFee: window.WenjinFormatters.getApcFee,
        getSubmissionUrl: window.WenjinFormatters.getSubmissionUrl,
        extractHttpUrl: window.WenjinFormatters.extractHttpUrl,
        isHttpUrl: window.WenjinFormatters.isHttpUrl,

        // Element Plus 图标
        Search: ElementPlusIconsVue.Search,
        Operation: ElementPlusIconsVue.Operation,
        Filter: ElementPlusIconsVue.Filter,
        Document: ElementPlusIconsVue.Document,
        Notebook: ElementPlusIconsVue.Notebook,
        ScaleToOriginal: ElementPlusIconsVue.ScaleToOriginal,
        Connection: ElementPlusIconsVue.Connection,
        Refresh: ElementPlusIconsVue.Refresh,
        DocumentCopy: ElementPlusIconsVue.DocumentCopy,
        Download: ElementPlusIconsVue.Download,
        TopRight: ElementPlusIconsVue.TopRight,
        Sunny: ElementPlusIconsVue.Sunny,
        Moon: ElementPlusIconsVue.Moon,
        Link: ElementPlusIconsVue.Link,
        Star: ElementPlusIconsVue.Star,
        Reading: ElementPlusIconsVue.Reading,
        Warning: ElementPlusIconsVue.Warning,
        WarningFilled: ElementPlusIconsVue.WarningFilled,
        InfoFilled: ElementPlusIconsVue.InfoFilled,
        List: ElementPlusIconsVue.List,
        School: ElementPlusIconsVue.School,
        Tickets: ElementPlusIconsVue.Tickets,
        Medal: ElementPlusIconsVue.Medal,
        Calendar: ElementPlusIconsVue.Calendar,
        Collection: ElementPlusIconsVue.Collection,
        Grid: ElementPlusIconsVue.Grid,
        PieChart: ElementPlusIconsVue.PieChart,
        DataLine: ElementPlusIconsVue.DataLine,
        User: ElementPlusIconsVue.User,
        Timer: ElementPlusIconsVue.Timer,
        Coin: ElementPlusIconsVue.Coin,
        Promotion: ElementPlusIconsVue.Promotion,
        Position: ElementPlusIconsVue.Position || ElementPlusIconsVue.Location,
        Aim: ElementPlusIconsVue.Aim || ElementPlusIconsVue.Search,
        Check: ElementPlusIconsVue.Check,
        Close: ElementPlusIconsVue.Close,
        View: ElementPlusIconsVue.View,
        Compass: ElementPlusIconsVue.Compass,
        Location: ElementPlusIconsVue.Location,
        Delete: ElementPlusIconsVue.Delete,
        Edit: ElementPlusIconsVue.Edit,
        Plus: ElementPlusIconsVue.Plus,
        ArrowLeft: ElementPlusIconsVue.ArrowLeft,
        Loading: ElementPlusIconsVue.Loading
      };
    }
  });

  app.use(ElementPlus);
  for (const [key, component] of Object.entries(ElementPlusIconsVue)) {
    app.component(key, component);
    app.component(key.toLowerCase(), component);
    const kebab = key.replace(/([a-z0-9])([A-Z])/g, '$1-$2').toLowerCase();
    app.component(kebab, component);
  }
  window.__vue_errors = [];
  window.__vue_warnings = [];
  app.config.errorHandler = (err, vm, info) => {
    window.__vue_errors.push({ message: err.message, stack: err.stack, info });
    console.error('=== VUE ERROR ===', err.message, info, err.stack);
  };
  app.config.warnHandler = (msg, vm, trace) => {
    window.__vue_warnings.push({ msg, trace });
    console.warn('=== VUE WARN ===', msg, trace);
  };
  window.__vm = app.mount('#app');

})(window);
