/**
 * ============================================================================
 * Wenjin-Lens (文津·选刊助手) — 选刊检索与联网查证业务模块
 * 职责：管理检索词、实时模糊联想、键盘导航、历史路由同步、结果详情与 AI 联网查证进度条。
 * ============================================================================
 */
(function (window) {
  'use strict';

  function createSearchModule(ctx) {
    const { ref, nextTick } = Vue;
    const { ElMessage } = ElementPlus;
    const { activeTab, debounce, fetchStats, loadTrackRecords } = ctx;

    const searchQuery = ref('');
    const searching = ref(false);
    const refreshing = ref(false);
    const ruleResult = ref(null);
    const candidatesResult = ref([]);
    const lastCandidatesCache = ref([]);

    // 联网查证进度条状态
    const refreshProgressVisible = ref(false);
    const refreshProgress = ref(0);
    const refreshStatus = ref('idle'); // 'idle' | 'running' | 'success' | 'error'
    const refreshStageText = ref('');
    const refreshElapsedSec = ref('0.0');
    const refreshTargetName = ref('');
    const refreshStep = ref(0);
    let refreshProgressTimer = null;
    let refreshHideTimer = null;

    // 模糊检索联想状态
    const searchHeroRef = ref(null);
    const journalDetailRef = ref(null);
    const fuzzySuggestions = ref([]);
    const suggestLoading = ref(false);
    const showSuggestions = ref(false);
    const suggestActiveIndex = ref(-1);
    let suggestReqSeq = 0;

    const currentJournal = ref(null);

    // 冲突/高风险定向联网多重校验状态（平时隐藏，仅冲突/存疑时按需触发）
    const conflictVerifying = ref(false);
    const conflictVerifyResult = ref(null);
    const conflictVerifyError = ref('');

    // URL 路由同步（支持浏览器前进/后退）
    const syncJournalUrl = (journalName, push = true) => {
      try {
        const url = new URL(window.location.href);
        if (journalName) {
          url.searchParams.set('q', journalName);
        } else {
          url.searchParams.delete('q');
        }
        if (push) {
          window.history.pushState({ journal: journalName || '' }, '', url.toString());
        } else {
          window.history.replaceState({ journal: journalName || '' }, '', url.toString());
        }
      } catch (_) {}
    };

    const closeSuggestions = () => {
      showSuggestions.value = false;
      suggestActiveIndex.value = -1;
    };

    const fetchSuggestionsRaw = async (rawQ) => {
      const q = (rawQ || '').trim();
      if (!q) {
        fuzzySuggestions.value = [];
        suggestLoading.value = false;
        showSuggestions.value = false;
        return;
      }
      const seq = ++suggestReqSeq;
      suggestLoading.value = true;
      showSuggestions.value = true;
      try {
        const res = await window.WenjinAPI.suggest(q, 12);
        if (seq !== suggestReqSeq) return; // 丢弃过期响应
        fuzzySuggestions.value = res.suggestions || [];
        suggestActiveIndex.value = -1;
      } catch (_) {
        if (seq === suggestReqSeq) fuzzySuggestions.value = [];
      } finally {
        if (seq === suggestReqSeq) suggestLoading.value = false;
      }
    };

    const debouncedFetchSuggestions = debounce((val) => {
      fetchSuggestionsRaw(val);
    }, 180);

    const onSearchQueryInput = (val) => {
      if (!val || !val.trim()) {
        fuzzySuggestions.value = [];
        closeSuggestions();
        return;
      }
      debouncedFetchSuggestions(val);
    };

    const onSearchInputFocus = () => {
      if (searchQuery.value.trim() && fuzzySuggestions.value.length > 0) {
        showSuggestions.value = true;
      } else if (searchQuery.value.trim().length >= 1) {
        debouncedFetchSuggestions(searchQuery.value);
      }
    };

    const moveSuggestCursor = (delta) => {
      if (!showSuggestions.value || fuzzySuggestions.value.length === 0) return;
      const len = fuzzySuggestions.value.length;
      suggestActiveIndex.value = (suggestActiveIndex.value + delta + len) % len;
    };

    const handleSearch = async (opts = {}) => {
      const pushHistory = opts.pushHistory !== false;
      const q = searchQuery.value.trim();
      if (!q) {
        ElMessage.warning('请输入期刊全称、ISSN、CN 或 检索规则');
        return;
      }

      closeSuggestions();
      searching.value = true;
      currentJournal.value = null;
      ruleResult.value = null;
      candidatesResult.value = [];
      conflictVerifyResult.value = null;
      conflictVerifyError.value = '';

      try {
        const data = await window.WenjinAPI.search(q);
        searching.value = false;

        if (data.type === 'journal') {
          currentJournal.value = data;
          syncJournalUrl(data.name, pushHistory);
          fetchStats();
          nextTick(() => {
            if (journalDetailRef.value && typeof journalDetailRef.value.scrollIntoView === 'function') {
              journalDetailRef.value.scrollIntoView({ behavior: 'smooth', block: 'start' });
            }
          });
          if (data.level_info && data.level_info.level === 'A1' && data.level_info.confidence === 'verified' && window.confetti) {
            window.confetti({ particleCount: 80, spread: 65, origin: { y: 0.6 } });
          }
        } else if (data.type === 'rule') {
          ruleResult.value = data;
          syncJournalUrl('', false);
        } else if (data.type === 'rule_need_zone') {
          ElMessage.warning(data.message);
        } else if (data.type === 'candidates') {
          candidatesResult.value = data.candidates || [];
          lastCandidatesCache.value = candidatesResult.value;
        } else {
          // 未精准命中时，主动尝试模糊检索兜底给出高相关候选卡片
          try {
            const sug = await window.WenjinAPI.suggest(q, 12);
            if (sug && sug.suggestions && sug.suggestions.length > 0) {
              candidatesResult.value = sug.suggestions;
              lastCandidatesCache.value = sug.suggestions;
              ElMessage.info(`未精准命中“${q}”，已为您模糊匹配 ${sug.suggestions.length} 本相关期刊`);
              return;
            }
          } catch (_) {}
          ElMessage.error(data.message || '未在目录及知识库中检索到该期刊');
        }
      } catch (e) {
        searching.value = false;
        ElMessage.error(e.message || '检索请求异常，请检查服务连接');
      }
    };

    const openJournalDetail = (name, pushHistory = true) => {
      const clean = String(name || '').trim();
      if (!clean) return;
      closeSuggestions();
      searchQuery.value = clean;
      activeTab.value = 'search';
      handleSearch({ pushHistory });
    };

    const selectSuggestion = (item) => {
      if (!item || !item.name) return;
      closeSuggestions();
      openJournalDetail(item.name);
    };

    const onSearchEnter = () => {
      if (showSuggestions.value && suggestActiveIndex.value >= 0 && fuzzySuggestions.value[suggestActiveIndex.value]) {
        selectSuggestion(fuzzySuggestions.value[suggestActiveIndex.value]);
        return;
      }
      closeSuggestions();
      handleSearch();
    };

    const highlightMatch = (text, query) => {
      const src = String(text || '');
      const esc = (s) =>
        s
          .replace(/&/g, '&amp;')
          .replace(/</g, '&lt;')
          .replace(/>/g, '&gt;')
          .replace(/"/g, '&quot;')
          .replace(/'/g, '&#39;');
      const q = String(query || '').trim();
      if (!q) return esc(src);
      const lowerSrc = src.toLowerCase();
      const lowerQ = q.toLowerCase();
      const idx = lowerSrc.indexOf(lowerQ);
      if (idx === -1) return esc(src);
      const out = [];
      let cursor = 0;
      let pos = idx;
      while (pos !== -1) {
        if (pos > cursor) out.push(esc(src.slice(cursor, pos)));
        out.push(`<mark class="fuzzy-highlight">${esc(src.slice(pos, pos + q.length))}</mark>`);
        cursor = pos + q.length;
        pos = lowerSrc.indexOf(lowerQ, cursor);
      }
      if (cursor < src.length) out.push(esc(src.slice(cursor)));
      return out.join('');
    };

    const backToSearchHome = () => {
      currentJournal.value = null;
      conflictVerifyResult.value = null;
      conflictVerifyError.value = '';
      if (lastCandidatesCache.value.length > 0) {
        candidatesResult.value = lastCandidatesCache.value;
      }
      syncJournalUrl('', true);
    };

    const quickSearch = (name) => {
      openJournalDetail(name, true);
    };

    const stopRefreshProgressTimer = () => {
      if (refreshProgressTimer) {
        clearInterval(refreshProgressTimer);
        refreshProgressTimer = null;
      }
    };

    const startRefreshProgress = (targetName) => {
      if (refreshHideTimer) {
        clearTimeout(refreshHideTimer);
        refreshHideTimer = null;
      }
      stopRefreshProgressTimer();
      refreshTargetName.value = targetName;
      refreshProgressVisible.value = true;
      refreshStatus.value = 'running';
      refreshProgress.value = 6;
      refreshStep.value = 1;
      refreshElapsedSec.value = '0.0';
      refreshStageText.value = '正在校验本地官方目录与 ISSN 刊号…';

      const startTs = Date.now();
      refreshProgressTimer = setInterval(() => {
        const elapsed = (Date.now() - startTs) / 1000;
        refreshElapsedSec.value = elapsed.toFixed(1);

        if (elapsed < 1.2) {
          refreshProgress.value = Math.min(24, Math.round(6 + elapsed * 15));
          refreshStep.value = 1;
          refreshStageText.value = '正在校验本地官方目录与 ISSN 刊号…';
        } else if (elapsed < 4.5) {
          refreshProgress.value = Math.min(58, Math.round(24 + (elapsed - 1.2) * 10.3));
          refreshStep.value = 2;
          refreshStageText.value = '正在并发查询 OpenAlex / DOAJ 开放学术元数据…';
        } else if (elapsed < 10.0) {
          refreshProgress.value = Math.min(84, Math.round(58 + (elapsed - 4.5) * 4.7));
          refreshStep.value = 3;
          refreshStageText.value = '正在调用 AI 深度核验审稿周期、版面费与投稿网址…';
        } else {
          refreshProgress.value = Math.min(95, Math.round(84 + Math.min(11, (elapsed - 10.0) * 0.8)));
          refreshStep.value = 4;
          refreshStageText.value = '正在汇总查证结果并等待回写知识库…';
        }
      }, 120);
    };

    const handleRefresh = async () => {
      if (refreshing.value) return;
      const q = (currentJournal.value ? currentJournal.value.name : searchQuery.value).trim();
      if (!q) {
        ElMessage.warning('请输入期刊全称后再进行联网查证');
        return;
      }

      closeSuggestions();
      refreshing.value = true;
      startRefreshProgress(q);
      try {
        const data = await window.WenjinAPI.refresh(q);
        stopRefreshProgressTimer();

        if (data.status === 'success') {
          refreshProgress.value = 100;
          refreshStatus.value = 'success';
          refreshStep.value = 4;
          refreshStageText.value = data.message || `已成功查证《${data.journal}》并回写知识库！`;
          ElMessage.success(refreshStageText.value);
          searchQuery.value = data.journal;
          await handleSearch({ pushHistory: false });
          if (loadTrackRecords) await loadTrackRecords();
          await fetchStats();
          refreshHideTimer = setTimeout(() => {
            refreshProgressVisible.value = false;
          }, 3200);
        } else {
          refreshStatus.value = 'error';
          refreshStageText.value = data.message || '联网核验未完成';
          ElMessage.warning(refreshStageText.value);
          refreshHideTimer = setTimeout(() => {
            refreshProgressVisible.value = false;
          }, 5000);
        }
      } catch (e) {
        stopRefreshProgressTimer();
        refreshStatus.value = 'error';
        refreshStageText.value = e.message || '联网查证失败，请确保本地网络畅通';
        ElMessage.error(refreshStageText.value);
        refreshHideTimer = setTimeout(() => {
          refreshProgressVisible.value = false;
        }, 5500);
      } finally {
        refreshing.value = false;
      }
    };

    const canShowConflictVerify = (jData) => {
      if (!jData || !window.WenjinFormatters) return false;
      const conf = window.WenjinFormatters.getConfidence(jData);
      const wosAlert = window.WenjinFormatters.getWosStatusAlert(jData);
      // 仅在真正存疑/冲突/异常收录 (doubtful 或 wos_status_alert) 时展示；
      // 常规 SCIE/SSCI 期刊的 tentative（中科院2025过渡期提示）与 verified 均不展示，避免日常误触消耗额度。
      return conf === 'doubtful' || Boolean(wosAlert);
    };

    const getVerdictTagType = (verdict) => {
      if (verdict === 'suspected_delisted' || verdict === 'suspected_on_hold') return 'danger';
      if (verdict === 'suspected_active') return 'warning';
      return 'info';
    };

    const getTrustTagType = (trustLevel) => {
      if (trustLevel === 'high') return 'success';
      if (trustLevel === 'medium') return 'warning';
      return 'info';
    };

    const handleVerifyConflict = async () => {
      if (conflictVerifying.value || !currentJournal.value) return;
      const q = (currentJournal.value.name || searchQuery.value || '').trim();
      if (!q) return;

      conflictVerifying.value = true;
      conflictVerifyError.value = '';
      try {
        const res = await window.WenjinAPI.verifyConflict(q);
        conflictVerifyResult.value = res;
        if (res.risk_escalation) {
          ElMessage.warning(`《${res.journal}》联网取证发现高风险移出/暂停线索，请查看下方原文链接`);
        } else {
          ElMessage.success(`已完成《${res.journal}》联网多重校验（共检索 ${(res.evidences || []).length} 条线索）`);
        }
      } catch (e) {
        conflictVerifyError.value = e.message || '联网多重校验失败，请检查网络或配置后重试';
        ElMessage.error(conflictVerifyError.value);
      } finally {
        conflictVerifying.value = false;
      }
    };

    const copyBrief = async () => {
      if (!currentJournal.value) return;
      const text = window.WenjinFormatters.generateBriefText(currentJournal.value);
      const ok = await window.WenjinFormatters.copyToClipboard(text);
      if (ok) {
        ElMessage.success('已成功生成并复制选刊决策简报至剪贴板！');
      } else {
        ElMessage.error('复制简报失败，请手动选取');
      }
    };

    const copyText = async (text) => {
      const ok = await window.WenjinFormatters.copyToClipboard(text);
      if (ok) {
        ElMessage.success('已复制到剪贴板！');
      } else {
        ElMessage.error('复制失败');
      }
    };

    return {
      searchQuery,
      searching,
      refreshing,
      refreshProgressVisible,
      refreshProgress,
      refreshStatus,
      refreshStageText,
      refreshElapsedSec,
      refreshTargetName,
      refreshStep,
      conflictVerifying,
      conflictVerifyResult,
      conflictVerifyError,
      canShowConflictVerify,
      getVerdictTagType,
      getTrustTagType,
      handleVerifyConflict,
      searchHeroRef,
      journalDetailRef,
      fuzzySuggestions,
      suggestLoading,
      showSuggestions,
      suggestActiveIndex,
      onSearchQueryInput,
      onSearchInputFocus,
      moveSuggestCursor,
      onSearchEnter,
      selectSuggestion,
      closeSuggestions,
      highlightMatch,
      backToSearchHome,
      openJournalDetail,
      currentJournal,
      ruleResult,
      candidatesResult,
      handleSearch,
      handleRefresh,
      quickSearch,
      copyBrief,
      copyText
    };
  }

  window.WenjinSearchModule = { create: createSearchModule };
})(window);
