/**
 * ============================================================================
 * Wenjin-Lens (文津·选刊助手) — 智能筛选业务模块
 * 职责：管理多维筛选条件（来源、级别、OA、研究范畴）、分页及防抖加载。
 * ============================================================================
 */
(function (window) {
  'use strict';

  function createFilterModule(ctx) {
    const { ref, computed } = Vue;
    const { ElMessage } = ElementPlus;
    const { debounce } = ctx;

    const filterScopeSource = ref('official'); // 'official' | 'track' | 'all'
    const filterLevel = ref('');
    const filterOA = ref('');
    const filterScope = ref('');
    const filterRecords = ref([]);
    const filterLoading = ref(false);
    const filterPage = ref(1);
    const filterPageSize = ref(20);

    const pagedFilterRecords = computed(() => {
      const start = (filterPage.value - 1) * filterPageSize.value;
      return filterRecords.value.slice(start, start + filterPageSize.value);
    });

    const loadFilterRecords = async () => {
      const conds = [];
      if (filterLevel.value) conds.push(`level=${filterLevel.value}`);
      if (filterOA.value) conds.push(`oa=${filterOA.value}`);
      if (filterScope.value) conds.push(`scope=${filterScope.value.trim()}`);

      filterLoading.value = true;
      try {
        const data = await window.WenjinAPI.filterTrack(conds.join(',') || 'all', filterScopeSource.value);
        filterRecords.value = data.records || [];
        filterPage.value = 1;
      } catch (e) {
        ElMessage.error('筛选数据加载失败');
      } finally {
        filterLoading.value = false;
      }
    };

    const debouncedLoadFilterRecords = debounce(() => {
      loadFilterRecords();
    }, 300);

    return {
      filterScopeSource,
      filterLevel,
      filterOA,
      filterScope,
      filterRecords,
      filterLoading,
      filterPage,
      filterPageSize,
      pagedFilterRecords,
      loadFilterRecords,
      debouncedLoadFilterRecords
    };
  }

  window.WenjinFilterModule = { create: createFilterModule };
})(window);
