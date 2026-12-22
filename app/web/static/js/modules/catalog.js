/**
 * ============================================================================
 * Wenjin-Lens (文津·选刊助手) — 官方目录与权威索引全景定位业务模块
 * 职责：管理广中医308号目录、CSCD、北大核心、中科院预警、折算规则与中科院1~4区镜像的分页/定位/筛选。
 * ============================================================================
 */
(function (window) {
  'use strict';

  function createCatalogModule(ctx) {
    const { ref, reactive, computed, nextTick, watch } = Vue;
    const { ElMessage } = ElementPlus;
    const { activeTab, isDark, currentJournal, searchQuery, handleSearch } = ctx;

    const gzucmsPage = ref(1);
    const gzucmsPageSize = ref(20);

    const catalogCategories = ref([]);
    const catalogLevelFilter = ref('ALL');
    const catalogSearch = ref('');
    const catalogLoading = ref(false);

    const catalogModalVisible = ref(false);
    const activeIndexTab = ref('gzucms'); // 'gzucms' | 'cscd' | 'pkucore' | 'cas_zone' | 'cas_warning' | 'rules'
    const locatorQuery = ref('');
    const locatorLoading = ref(false);
    const locatorResult = ref(null);
    const catalogModalFilter = ref('ALL');

    // 中科院 1~4 区国际期刊开源历史镜像状态
    const casJournals = ref([]);
    const casTotal = ref(0);
    const casPage = ref(1);
    const casPageSize = ref(20);
    const casZoneFilter = ref('');
    const casCatFilter = ref('ALL');
    const casTopFilter = ref('');
    const casWosFilter = ref(''); // '' | 'SCIE' | 'SSCI' | 'AHCI' | 'ESCI'
    const casSearch = ref('');
    const casLoading = ref(false);
    const casCategories = ref([]);
    const casDisclaimer = ref('⚠️ 本中科院分区数据来源于公开历史开源镜像整理版，其中科院分区在线服务已于2026-09-30关停。仅供选刊参考，实际成果认定请以论文发表当年中国科学院文献情报中心官方最新版本为准。');

    // 北大中文核心与 CSCD 交互分页与学科筛选状态
    const pkuPage = ref(1);
    const pkuPageSize = ref(20);
    const pkuSubjectFilter = ref('ALL');
    const pkuSearch = ref('');

    const cscdPage = ref(1);
    const cscdPageSize = ref(20);
    const cscdTypeFilter = ref('ALL'); // 'ALL' | 'core' | 'ext'
    const cscdSearch = ref('');

    const allIndexes = reactive({
      gzucms: { meta: {}, categories: [], journals: [], rules: [] },
      chinese_core: { meta: {}, journals: [] },
      cas_warning: { meta: {}, journals: [] }
    });

    const loadCatalog = async () => {
      catalogLoading.value = true;
      try {
        const data = await window.WenjinAPI.getCatalog();
        catalogCategories.value = data.categories || [];
        nextTick(() => {
          window.WenjinCatalogChart.render('catalogChartCanvas', catalogCategories.value, isDark.value);
        });
      } catch (e) {
        ElMessage.error('官方目录加载失败');
      } finally {
        catalogLoading.value = false;
      }
    };

    const filteredCatalogCategories = computed(() => {
      const lvl = catalogLevelFilter.value;
      const search = catalogSearch.value.trim().toLowerCase();

      return catalogCategories.value
        .map((cat) => {
          if (lvl !== 'ALL' && cat.level !== lvl) {
            return { ...cat, items: [] };
          }
          const filteredItems = (cat.items || []).filter(
            (item) => !search || item.name.toLowerCase().includes(search)
          );
          return { ...cat, items: filteredItems };
        })
        .filter((cat) => cat.items.length > 0);
    });

    const fetchCasCategories = async () => {
      try {
        const res = await window.WenjinAPI.getCasCategories();
        casCategories.value = res.categories || [];
      } catch (e) {
        console.warn('[App] 加载中科院学科分类异常:', e);
      }
    };

    const fetchCasJournals = async () => {
      casLoading.value = true;
      try {
        const res = await window.WenjinAPI.getCasJournals({
          zone: casZoneFilter.value || undefined,
          category: casCatFilter.value !== 'ALL' ? casCatFilter.value : undefined,
          is_top: casTopFilter.value !== '' ? casTopFilter.value : undefined,
          wos_type: (casWosFilter.value && casWosFilter.value !== 'ALL') ? casWosFilter.value : undefined,
          q: casSearch.value || undefined,
          page: casPage.value,
          page_size: casPageSize.value
        });
        casJournals.value = res.journals || [];
        casTotal.value = res.total || 0;
        if (res.disclaimer) casDisclaimer.value = res.disclaimer;
      } catch (e) {
        ElMessage.error('国际期刊列表加载失败');
      } finally {
        casLoading.value = false;
      }
    };

    const openCasZoneFullList = (zone, wosType = '') => {
      casZoneFilter.value = zone ? String(zone) : '';
      casWosFilter.value = wosType || '';
      casCatFilter.value = 'ALL';
      casTopFilter.value = '';
      casSearch.value = '';
      casPage.value = 1;
      catalogModalVisible.value = true;
      activeIndexTab.value = 'cas_zone';
      fetchCasJournals();
    };

    let indexesLoaded = false;
    const loadAllIndexes = async () => {
      if (indexesLoaded) return;
      try {
        const data = await window.WenjinAPI.getAllIndexes();
        if (data) {
          if (data.gzucms) Object.assign(allIndexes.gzucms, data.gzucms);
          if (data.chinese_core) {
            allIndexes.chinese_core.meta = data.chinese_core.meta || {};
            allIndexes.chinese_core.journals = (window.Vue && window.Vue.markRaw)
              ? window.Vue.markRaw(data.chinese_core.journals || [])
              : (data.chinese_core.journals || []);
          }
          if (data.cas_warning) Object.assign(allIndexes.cas_warning, data.cas_warning);
          indexesLoaded = true;
        }
      } catch (e) {
        console.warn('[App] 权威索引库全景数据加载异常:', e);
      }
    };

    const performLocate = async (targetQuery = null, preferredTab = null) => {
      const q = (targetQuery !== null ? targetQuery : locatorQuery.value).trim();
      if (!q) {
        locatorResult.value = null;
        return;
      }
      locatorQuery.value = q;
      locatorLoading.value = true;
      try {
        const res = await window.WenjinAPI.locateInIndexes(q);
        locatorResult.value = res;
        if (preferredTab) {
          activeIndexTab.value = preferredTab;
        } else if (res && res.found && res.matches) {
          if (res.matches.gzucms && res.matches.gzucms.length > 0) {
            activeIndexTab.value = 'gzucms';
          } else if (res.matches.cscd && res.matches.cscd.length > 0) {
            activeIndexTab.value = 'cscd';
          } else if (res.matches.pkucore && res.matches.pkucore.length > 0) {
            activeIndexTab.value = 'pkucore';
          } else if (res.matches.cas_warning && res.matches.cas_warning.length > 0) {
            activeIndexTab.value = 'cas_warning';
          } else if (res.matches.cas_jcr && res.matches.cas_jcr.length > 0) {
            activeIndexTab.value = 'cas_zone';
            casZoneFilter.value = '';
            casWosFilter.value = '';
            casCatFilter.value = 'ALL';
            casTopFilter.value = '';
            casSearch.value = q;
            casPage.value = 1;
            fetchCasJournals();
          } else if (res.matches.rules && res.matches.rules.length > 0) {
            activeIndexTab.value = 'rules';
          }
        }
      } catch (e) {
        ElMessage.error('目录定位检索异常，请重试');
      } finally {
        locatorLoading.value = false;
      }
    };

    const openCatalogModal = async (tab = 'gzucms', targetName = '', levelFilter = 'ALL', wosType = '') => {
      loadAllIndexes();
      catalogModalVisible.value = true;
      const changedTab = activeIndexTab.value !== tab;
      activeIndexTab.value = tab;
      if (levelFilter) {
        catalogModalFilter.value = levelFilter;
      }
      if (wosType) {
        casWosFilter.value = wosType;
      }
      if (tab === 'cas_zone' && !targetName && (!changedTab || casJournals.value.length > 0)) {
        fetchCasJournals();
      }
      if (targetName) {
        locatorQuery.value = targetName;
        await performLocate(targetName, tab);
      }
    };

    const handleTabChange = (tabName) => {
      // 由 watch(activeIndexTab) 统一触发首次拉取，避免重复请求
      if (tabName !== 'cas_zone') return;
    };

    watch(activeIndexTab, (newTab) => {
      if (newTab === 'cas_zone' && casJournals.value.length === 0) {
        fetchCasJournals();
      }
    });

    const locateCurrentJournal = async () => {
      if (currentJournal.value && currentJournal.value.name) {
        await performLocate(currentJournal.value.name);
      } else {
        ElMessage.info('当前未检索期刊，请输入刊名进行定位');
      }
    };

    const clearLocator = () => {
      locatorQuery.value = '';
      locatorResult.value = null;
    };

    const jumpFromCatalogToSearch = (journalName) => {
      if (!journalName) return;
      catalogModalVisible.value = false;
      activeTab.value = 'search';
      searchQuery.value = journalName;
      handleSearch();
    };

    const locatedMatchesSet = computed(() => {
      if (!locatorResult.value || !locatorResult.value.matches) return new Set();
      let key = activeIndexTab.value;
      if (key === 'chinese_core') key = 'cscd';
      if (key === 'cas_zone') key = 'cas_jcr';
      const matches = locatorResult.value.matches[key] || [];
      const s = new Set();
      matches.forEach((m) => {
        const mName = (m.name || '').trim().toLowerCase();
        const mIssn = (m.issn || '').replace(/[^0-9Xx]/g, '').toUpperCase();
        if (mName) s.add(mName);
        if (mIssn) s.add(mIssn);
      });
      return s;
    });

    const isRowLocated = (row) => {
      if (!locatedMatchesSet.value.size) return false;
      const rowName = (row.name || '').trim().toLowerCase();
      const rowIssn = (row.issn || '').replace(/[^0-9Xx]/g, '').toUpperCase();
      return (rowName && locatedMatchesSet.value.has(rowName)) || (rowIssn && locatedMatchesSet.value.has(rowIssn));
    };

    const catalogTableRowClass = ({ row }) => {
      return isRowLocated(row) ? 'row-located-highlight' : '';
    };

    const filteredGzucmsFlat = computed(() => {
      const cats = allIndexes.gzucms.categories || catalogCategories.value || [];
      const lvl = catalogModalFilter.value;
      const q = locatorQuery.value.trim().toLowerCase();
      let list = [];
      cats.forEach((cat) => {
        if (lvl !== 'ALL' && cat.level !== lvl) return;
        (cat.items || []).forEach((item, idx) => {
          list.push({
            ...item,
            level: cat.level,
            category: cat.name,
            position_index: idx + 1,
            official_serial: item.serial || String(idx + 1),
            position_desc: `【${cat.name}】第 ${item.serial || (idx + 1)} 项`
          });
        });
      });
      if (q && (!locatorResult.value || !locatorResult.value.found)) {
        list = list.filter((item) =>
          item.name.toLowerCase().includes(q) ||
          (item.publisher && item.publisher.toLowerCase().includes(q)) ||
          (item.remark && item.remark.toLowerCase().includes(q))
        );
      }
      return list;
    });

    watch(catalogModalFilter, () => {
      gzucmsPage.value = 1;
    });

    watch(locatorQuery, () => {
      gzucmsPage.value = 1;
      cscdPage.value = 1;
      pkuPage.value = 1;
    });

    const pagedGzucmsFlat = computed(() => {
      const start = (gzucmsPage.value - 1) * gzucmsPageSize.value;
      return filteredGzucmsFlat.value.slice(start, start + gzucmsPageSize.value);
    });

    const filteredCscdList = computed(() => {
      const journals = allIndexes.chinese_core.journals || [];
      const q = (cscdSearch.value || locatorQuery.value || '').trim().toLowerCase();
      const typeF = cscdTypeFilter.value;
      let list = journals.filter((j) => j.cscd_core || j.cscd_ext);
      if (typeF === 'core') {
        list = list.filter((j) => j.cscd_core);
      } else if (typeF === 'ext') {
        list = list.filter((j) => j.cscd_ext);
      }
      let mapped = list.map((j, idx) => ({
        ...j,
        position_index: idx + 1,
        cscd_type: j.cscd_core ? 'CSCD核心库 (从高升A2)' : 'CSCD扩展库 (认定A4)',
        position_desc: `CSCD 数据库第 ${idx + 1} 项`
      }));
      if (q && (!locatorResult.value || !locatorResult.value.found || cscdSearch.value)) {
        mapped = mapped.filter((j) =>
          (j.name && j.name.toLowerCase().includes(q)) ||
          (j.issn && j.issn.toLowerCase().includes(q)) ||
          (j.cn && j.cn.toLowerCase().includes(q)) ||
          (j.publisher && j.publisher.toLowerCase().includes(q)) ||
          (j.subject && j.subject.toLowerCase().includes(q))
        );
      }
      return mapped;
    });

    const pagedCscdList = computed(() => {
      const start = (cscdPage.value - 1) * cscdPageSize.value;
      return filteredCscdList.value.slice(start, start + cscdPageSize.value);
    });

    const pkuSubjects = computed(() => {
      const journals = allIndexes.chinese_core.journals || [];
      const set = new Set();
      journals.filter((j) => j.pkucore && j.subject).forEach((j) => set.add(j.subject));
      return Array.from(set).sort();
    });

    const filteredPkuList = computed(() => {
      const journals = allIndexes.chinese_core.journals || [];
      const q = (pkuSearch.value || locatorQuery.value || '').trim().toLowerCase();
      const subj = pkuSubjectFilter.value;
      let list = journals.filter((j) => j.pkucore);
      if (subj !== 'ALL') {
        list = list.filter((j) => j.subject === subj);
      }
      let mapped = list.map((j, idx) => ({
        ...j,
        position_index: idx + 1,
        pku_version: '北大核心 (第10版/2023-2024最新版)',
        position_desc: `北大中文核心第 ${idx + 1} 项`
      }));
      if (q && (!locatorResult.value || !locatorResult.value.found || pkuSearch.value)) {
        mapped = mapped.filter((j) =>
          (j.name && j.name.toLowerCase().includes(q)) ||
          (j.issn && j.issn.toLowerCase().includes(q)) ||
          (j.cn && j.cn.toLowerCase().includes(q)) ||
          (j.publisher && j.publisher.toLowerCase().includes(q)) ||
          (j.subject && j.subject.toLowerCase().includes(q))
        );
      }
      return mapped;
    });

    const pagedPkuList = computed(() => {
      const start = (pkuPage.value - 1) * pkuPageSize.value;
      return filteredPkuList.value.slice(start, start + pkuPageSize.value);
    });

    const filteredCasWarningList = computed(() => {
      const journals = allIndexes.cas_warning.journals || [];
      const q = locatorQuery.value.trim().toLowerCase();
      let list = journals.map((j, idx) => ({
        ...j,
        position_index: idx + 1,
        position_desc: `中科院预警名单第 ${idx + 1} 项`
      }));
      if (q && (!locatorResult.value || !locatorResult.value.found)) {
        list = list.filter((j) =>
          (j.name && j.name.toLowerCase().includes(q)) ||
          (j.issn && j.issn.toLowerCase().includes(q)) ||
          (j.publisher && j.publisher.toLowerCase().includes(q)) ||
          (j.reason && j.reason.toLowerCase().includes(q))
        );
      }
      return list;
    });

    const filteredRulesList = computed(() => {
      const rules = allIndexes.gzucms.rules || [];
      const q = locatorQuery.value.trim().toLowerCase();
      let list = rules.map((r, idx) => ({
        ...r,
        position_index: idx + 1,
        position_desc: `折算规则条目第 ${idx + 1} 条`
      }));
      if (q && (!locatorResult.value || !locatorResult.value.found)) {
        list = list.filter((r) =>
          (r.name && r.name.toLowerCase().includes(q)) ||
          (r.desc && r.desc.toLowerCase().includes(q)) ||
          (r.level && r.level.toLowerCase().includes(q))
        );
      }
      return list;
    });

    const gzucmsLevelCounts = computed(() => {
      const cats = allIndexes.gzucms.categories || catalogCategories.value || [];
      const counts = { ALL: 0, A1: 0, A2: 0, A3: 0, A4: 0, B: 0 };
      cats.forEach((cat) => {
        const len = (cat.items || []).length;
        counts.ALL += len;
        if (counts[cat.level] !== undefined) counts[cat.level] = len;
      });
      return counts;
    });

    const cscdCoreCount = computed(() => (allIndexes.chinese_core.journals || []).filter((j) => j.cscd_core).length);
    const cscdExtCount = computed(() => (allIndexes.chinese_core.journals || []).filter((j) => j.cscd_ext).length);
    const cscdTotalCount = computed(() => (allIndexes.chinese_core.journals || []).filter((j) => j.cscd_core || j.cscd_ext).length);
    const pkuTotalCount = computed(() => (allIndexes.chinese_core.journals || []).filter((j) => j.pkucore).length);

    return {
      gzucmsPage,
      gzucmsPageSize,
      gzucmsLevelCounts,
      cscdCoreCount,
      cscdExtCount,
      cscdTotalCount,
      pkuTotalCount,
      catalogCategories,
      catalogLevelFilter,
      catalogSearch,
      catalogLoading,
      filteredCatalogCategories,
      loadCatalog,
      catalogModalVisible,
      activeIndexTab,
      locatorQuery,
      locatorLoading,
      locatorResult,
      allIndexes,
      catalogModalFilter,
      loadAllIndexes,
      filteredGzucmsFlat,
      pagedGzucmsFlat,
      filteredCscdList,
      pagedCscdList,
      cscdPage,
      cscdPageSize,
      cscdTypeFilter,
      cscdSearch,
      filteredPkuList,
      pagedPkuList,
      pkuPage,
      pkuPageSize,
      pkuSubjectFilter,
      pkuSearch,
      pkuSubjects,
      filteredCasWarningList,
      filteredRulesList,
      casJournals,
      casTotal,
      casPage,
      casPageSize,
      casZoneFilter,
      casCatFilter,
      casTopFilter,
      casWosFilter,
      casSearch,
      casLoading,
      casCategories,
      casDisclaimer,
      fetchCasJournals,
      fetchCasCategories,
      openCasZoneFullList,
      openCatalogModal,
      performLocate,
      locateCurrentJournal,
      clearLocator,
      jumpFromCatalogToSearch,
      handleTabChange,
      catalogTableRowClass,
      isRowLocated
    };
  }

  window.WenjinCatalogModule = { create: createCatalogModule };
})(window);
