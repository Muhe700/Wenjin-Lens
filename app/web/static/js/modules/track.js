/**
 * ============================================================================
 * Wenjin-Lens (文津·选刊助手) — 决策台账与多用户隔离业务模块
 * 职责：管理选刊台账读取、关键词过滤、分页、单条增删、清空以及多用户账户切换/新建。
 * ============================================================================
 */
(function (window) {
  'use strict';

  function createTrackModule(ctx) {
    const { ref, computed, watch } = Vue;
    const { ElMessage } = ElementPlus;
    const { fetchStats } = ctx;

    const currentUserId = ref(window.WenjinAPI.getUserId());
    const trackRecords = ref([]);
    const trackSearch = ref('');
    const trackLoading = ref(false);
    const trackPage = ref(1);
    const trackPageSize = ref(20);
    const userDialogVisible = ref(false);
    const newUserIdInput = ref('');

    const loadTrackRecords = async () => {
      trackLoading.value = true;
      try {
        const data = await window.WenjinAPI.getTrack();
        trackRecords.value = data.records || [];
      } catch (e) {
        ElMessage.error('台账数据加载失败');
      } finally {
        trackLoading.value = false;
      }
    };

    const filteredTrackRecords = computed(() => {
      const q = trackSearch.value.trim().toLowerCase();
      if (!q) return trackRecords.value;
      return trackRecords.value.filter(
        (r) =>
          (r['期刊名称'] || '').toLowerCase().includes(q) ||
          (r['ISSN / CN'] || '').toLowerCase().includes(q) ||
          (r['广中医认定级别'] || '').toLowerCase().includes(q)
      );
    });

    watch(trackSearch, () => {
      trackPage.value = 1;
    });

    const pagedTrackRecords = computed(() => {
      const start = (trackPage.value - 1) * trackPageSize.value;
      return filteredTrackRecords.value.slice(start, start + trackPageSize.value);
    });

    const handleDeleteTrack = async (journalName) => {
      if (!journalName) return;
      try {
        const res = await window.WenjinAPI.deleteTrack(journalName);
        ElMessage.success(res.message || `已从台账中移出《${journalName}》`);
        await loadTrackRecords();
        await fetchStats();
      } catch (e) {
        ElMessage.error(e.message || '删除期刊失败');
      }
    };

    const handleClearTrack = async () => {
      try {
        const res = await window.WenjinAPI.clearTrack();
        ElMessage.success(res.message || '选刊决策台账已成功清空');
        await loadTrackRecords();
        await fetchStats();
      } catch (e) {
        ElMessage.error(e.message || '清空台账失败');
      }
    };

    const isJournalInTrack = (journalName) => {
      if (!journalName) return false;
      const target = journalName.trim().toLowerCase();
      return trackRecords.value.some(
        (r) => (r['期刊名称'] || '').trim().toLowerCase() === target
      );
    };

    const handleToggleTrack = async (journalName) => {
      if (!journalName) return;
      if (isJournalInTrack(journalName)) {
        await handleDeleteTrack(journalName);
      } else {
        try {
          const res = await window.WenjinAPI.addToTrack(journalName);
          ElMessage.success(res.message || `已成功将《${journalName}》收录至台账`);
          await loadTrackRecords();
          await fetchStats();
        } catch (e) {
          ElMessage.error(e.message || '收录台账失败');
        }
      }
    };

    const openUserDialog = () => {
      newUserIdInput.value = currentUserId.value;
      userDialogVisible.value = true;
    };

    const handleSwitchUser = async () => {
      const uid = (newUserIdInput.value || '').trim();
      if (!uid) {
        ElMessage.warning('请输入有效的台账账户名称或标识');
        return;
      }
      window.WenjinAPI.setUserId(uid);
      currentUserId.value = window.WenjinAPI.getUserId();
      userDialogVisible.value = false;
      ElMessage.success(`已切换至台账账户: ${currentUserId.value}`);
      await loadTrackRecords();
      await fetchStats();
    };

    const handleCreateNewUser = async () => {
      const randStr = Math.random().toString(36).substring(2, 10);
      const newUid = `user_${randStr}`;
      window.WenjinAPI.setUserId(newUid);
      currentUserId.value = newUid;
      userDialogVisible.value = false;
      ElMessage.success(`已新建独立台账账户: ${currentUserId.value}`);
      await loadTrackRecords();
      await fetchStats();
    };

    return {
      currentUserId,
      trackRecords,
      trackSearch,
      trackLoading,
      trackPage,
      trackPageSize,
      userDialogVisible,
      newUserIdInput,
      loadTrackRecords,
      filteredTrackRecords,
      pagedTrackRecords,
      handleDeleteTrack,
      handleClearTrack,
      isJournalInTrack,
      handleToggleTrack,
      openUserDialog,
      handleSwitchUser,
      handleCreateNewUser
    };
  }

  window.WenjinTrackModule = { create: createTrackModule };
})(window);
