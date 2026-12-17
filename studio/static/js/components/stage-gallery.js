/* ============================================================================
 * Tela Studio Shared 4-Stage Media Viewer, X-Ray/PiP Swap Stage,
 * Paginated Output Gallery & Workspace Parameter Replay
 * ========================================================================== */

import {
  state,
  GAL_PAGE_SIZE,
  SchemaMigrator,
} from '../core/store-schema.js';
import {
  esc,
  toast,
  registerActions,
  invokeAction,
  _parseSizePairJs,
  buildThumbUrl,
  releaseVideoEl,
} from '../core/binding-actions.js';
import { callApiJson } from '../core/api-stream.js';
import {
  inferVideoTargetRoleJs,
  refreshCompatibilitySelects,
  renderDialList,
  renderExtraLoras,
  setTask,
  syncAllSearchSelects,
  syncBatchField,
  syncChainedUpscale,
  syncControlField,
  syncLatentUpscale,
  syncSparkReblockReuse,
  updateImgEngineBadge,
} from './shared-panels.js';
import {
  _classifyRatioJs,
  _normalizeRefmodItems,
  applySuggestedMediaAspect,
  renderRefmodLists,
} from './media-prompt.js';
import {
  renderImgRefList,
  renderInpaintDrops,
  renderUpscaleDrops,
  setImgSubmode,
  syncImgField,
  syncInpaintField,
  syncUpscaleField,
} from '../workspaces/image-upscale.js';
import {
  _findSameFamilyLoraForRole,
  _shotBaseName,
  drawSig,
  onVidDurPreset,
  renderSwapDrops,
  renderSwapExtraList,
  renderVidDrops,
  renderVidMultiList,
  setShotsMode,
  setSwapCharType,
  setSwapEngine,
  setVidSubmode,
  syncExtendField,
  syncShotsFollowFirst,
  syncShotsSplitExport,
  syncSwapField,
  syncVidField,
  updateBeginnerSyncBanner,
} from '../workspaces/video-swap.js';

function _sgGetI18n() {
  return typeof I18n !== 'undefined' ? I18n : globalThis.I18n;
}

function _sgSetIfOpt(id, val, fb) {
  const el = document.getElementById(id);
  if (!el || val == null) return;
  el.value = [...el.options].some(o => o.value === val) ? val : (fb ?? el.value);
}

function _sgApplyChainedUpscaleParams(kind, p, withInterval = true) {
  syncChainedUpscale(kind, 'upscaler', p.upscaler || 'off');
  if (p.upscaler_scale != null) syncChainedUpscale(kind, 'scale', p.upscaler_scale);
  if (p.upscaler_quant != null) syncChainedUpscale(kind, 'quant', p.upscaler_quant);
  if (p.upscaler_detail != null) syncChainedUpscale(kind, 'detail', p.upscaler_detail);
  if (withInterval && p.upscaler_interval != null) syncChainedUpscale(kind, 'interval', p.upscaler_interval);
  if (p.upscaler_color_fix != null) syncChainedUpscale(kind, 'colorFix', p.upscaler_color_fix);
  if (p.upscaler_tile != null) syncChainedUpscale(kind, 'tile', p.upscaler_tile);
}

function _sgApplyLatentUpscaleParams(kind, px, p) {
  syncLatentUpscale(kind, 'latentUpscaler', p.latent_upscaler || 'off');
  _sgSetIfOpt(px + 'LuMode', p.latent_upscaler_mode || 'split', 'split');
  syncLatentUpscale(kind, 'mode', p.latent_upscaler_mode || 'split');
  const s1El = document.getElementById(px + 'LuS1');
  if (s1El) s1El.value = (p.latent_upscaler_s1 && Number(p.latent_upscaler_s1) > 0) ? p.latent_upscaler_s1 : '';
  syncLatentUpscale(kind, 's1', p.latent_upscaler_s1 || 0);
  const s2El = document.getElementById(px + 'LuS2');
  if (s2El) s2El.value = (p.latent_upscaler_s2 && Number(p.latent_upscaler_s2) > 0) ? p.latent_upscaler_s2 : '';
  syncLatentUpscale(kind, 's2', p.latent_upscaler_s2 || 0);
  syncLatentUpscale(kind, 'denoise', p.latent_upscaler_denoise ?? 0.45);
}

function _sgApplyV0521Fields(px, p) {
  const gEl = document.getElementById(px + 'Guidance');
  if (gEl) {
    const g = String(p.guidance ?? '').trim();
    gEl.value = (g.toLowerCase() === 'off' || g.toLowerCase() === 'none') ? '' : g;
  }
  const sEl = document.getElementById(px + 'Slg');
  if (sEl) {
    const s = String(p.slg ?? '').trim();
    sEl.value = (s.toLowerCase() === 'off' || s.toLowerCase() === 'none') ? '' : s;
  }
  const resVal = String(p.refiner_residency || 'auto');
  const resEl = document.getElementById(px + 'RefinerRes');
  if (resEl) {
    if (resEl.options?.length) _sgSetIfOpt(px + 'RefinerRes', resVal, 'auto');
    else resEl.value = resVal;
  }
  const metaVal = String(p.metadata_mode || 'embed');
  const metaEl = document.getElementById(px + 'MetaMode');
  if (metaEl) {
    if (metaEl.options?.length) _sgSetIfOpt(px + 'MetaMode', metaVal, 'embed');
    else metaEl.value = metaVal;
  }
}

/* ================= GALLERY LOAD & COMPLETION SYNC ================= */

export async function loadGallery() {
  try {
    const qs = galStarredOnly ? '?starred_only=true' : '';
    const data = await callApiJson('/api/gallery' + qs);
    galleryItems = data.items || [];
    renderGallery();
  } catch {}
}

export async function toggleGalleryStarFilter() {
  galStarredOnly = !galStarredOnly;
  galPageByTask[task] = 1;
  document.getElementById('galStarFilterBtn')?.classList?.toggle('active', !!galStarredOnly);
  await loadGallery();
}

export async function toggleGalleryStar(kind, rel, name, ev) {
  if (ev?.stopPropagation) ev.stopPropagation();
  const key = rel || name;
  const item = (galleryItems || []).find(x => x.kind === kind && ((x.rel || x.name) === key || x.name === name));
  const nextStarred = item ? !item.starred : true;
  try {
    const res = await callApiJson('/api/gallery/star', {
      method: 'POST',
      body: JSON.stringify({ kind, rel: key, name: name || rel, starred: nextStarred }),
    });
    if (item) item.starred = !!res.starred;
    if (activeStageItem && activeStageItem.kind === kind && ((activeStageItem.rel || activeStageItem.name) === key || activeStageItem.name === name)) {
      activeStageItem.starred = !!res.starred;
    }
    if (galStarredOnly && !res.starred) {
      galleryItems = (galleryItems || []).filter(x => !(x.kind === kind && ((x.rel || x.name) === key || x.name === name)));
    }
    renderGallery();
  } catch (err) {
    toast(err.message || '操作失败');
  }
}

export async function refreshGallerySafe() {
  if (_galleryReloadPromise) return _galleryReloadPromise;
  _galleryReloadPromise = loadGallery().finally(() => { _galleryReloadPromise = null; });
  return _galleryReloadPromise;
}

export async function syncGalleryForCompletedTask(snap) {
  const rawSeq = snap?.completion_seq;
  if (rawSeq === undefined || rawSeq === null) return;
  const seq = Number(rawSeq) || 0;
  if (seq <= lastSeenCompletionSeq) return;
  lastSeenCompletionSeq = seq;

  const comp = snap?.last_completed || null;
  if (comp && comp.status === 'failed' && snap?.active) {
    toast(_sgGetI18n().text('❌ ' + (comp.error || '队列中有一项任务失败，请查看日志')));
  }
  await refreshGallerySafe();
  if (document.getElementById('taskDrawerModal')?.classList.contains('open')) {
    invokeAction('loadHistoryList');
  }
  if (comp && comp.status === 'done' && ['swap', 'video', 'image', 'upscale'].includes(comp.kind)) {
    const resObj = comp.result || {
      kind: comp.kind,
      name: comp.output_name,
      rel: comp.output_rel || comp.output_name,
      url: comp.result_url,
      orig_url: comp.orig_url || '',
    };
    const found = galleryItems.find(x => (x.rel || x.name) === (resObj.rel || resObj.name)) || resObj;
    if (comp.kind === task && found) {
      activeStageItem = found;
      renderActiveStage();
      renderGallery();
    }
  }
}

/* ================= 4-STAGE VIEWER & PAGINATED GALLERY ================= */

export function syncGalleryActiveCard() {
  const row = document.getElementById('galRow');
  if (!row || typeof row.querySelectorAll !== 'function') return false;
  const actKey = activeStageItem ? (activeStageItem.rel || activeStageItem.name) : '';
  let matched = false;
  row.querySelectorAll('.gal-card[data-rel]').forEach(card => {
    const isAct = !!actKey && card.dataset?.rel === actKey;
    card.classList?.toggle('active', isAct);
    if (isAct) matched = true;
  });
  return matched;
}

export function selectGalleryItem(item) {
  activeStageItem = item;
  if (item.kind && item.kind !== task) {
    setTask(item.kind);
    return;
  }
  renderActiveStage();
  if (!syncGalleryActiveCard()) renderGallery();
}

const _UP_ALL_VIDS = ['vidUpSideOrig', 'vidUpSideOut', 'vidUpCurtOrig', 'vidUpCurtOut', 'vidUpXrayOrig', 'vidUpXrayOut'];
const _UP_ALL_IMGS = ['imgUpSideOrig', 'imgUpSideOut', 'imgUpCurtOrig', 'imgUpCurtOut', 'imgUpXrayOrig', 'imgUpXrayOut'];

const _STAGE_VIDEOS_BY_TASK = {
  swap: ['vidSwapOrig', 'vidSwapOut', 'vidCurtOrig', 'vidCurtOut', 'vidXrayOrig', 'vidXrayOut'],
  video: ['vidMainOut'],
  upscale: ['vidUpOut', ..._UP_ALL_VIDS],
};

export function releaseStageVideos(exceptTask = '') {
  Object.entries(_STAGE_VIDEOS_BY_TASK).forEach(([k, ids]) => {
    if (exceptTask && k === exceptTask) return;
    ids.forEach(id => releaseVideoEl(document.getElementById(id)));
  });
}

export function pauseAllStageVideos() {
  ['vidSwapOrig', 'vidSwapOut', 'vidCurtOrig', 'vidCurtOut', 'vidXrayOrig', 'vidXrayOut', 'vidMainOut', 'vidUpOut', ..._UP_ALL_VIDS].forEach(id => {
    const v = document.getElementById(id);
    if (v) { try { v.pause(); } catch {} }
  });
}

export function clearActiveStage() {
  pauseAllStageVideos();
  activeStageItem = null;
  releaseStageVideos('');
  ['imgUpOut', 'imgMainOut', ..._UP_ALL_IMGS].forEach(id => {
    const el = document.getElementById(id);
    if (!el) return;
    try { el.removeAttribute?.('src'); if ('src' in el) el.src = ''; } catch {}
  });
  ['stSwapMeta', 'stVidMeta', 'stImgMeta', 'stUpMeta'].forEach(id => {
    const el = document.getElementById(id);
    if (el) el.textContent = '';
  });
  renderActiveStage();
  renderGallery();
}

function _activeUpscaleCompareMode() {
  if (!document.getElementById('up-xray-box')?.classList?.contains('hidden')) return 'xray';
  if (!document.getElementById('up-curt-box')?.classList?.contains('hidden')) return 'curtain';
  return 'side';
}

function _upscalePaneIds(m, isVid) {
  const px = isVid ? 'vidUp' : 'imgUp';
  if (m === 'xray') return [`${px}XrayOut`, `${px}XrayOrig`];
  if (m === 'curtain') return [`${px}CurtOut`, `${px}CurtOrig`];
  return [`${px}SideOut`, `${px}SideOrig`];
}

function _activeSwapCompareMode() {
  if (!document.getElementById('sw-xray-box')?.classList?.contains('hidden')) return 'xray';
  if (!document.getElementById('sw-curt-box')?.classList?.contains('hidden')) return 'curtain';
  return 'side';
}

function _swapPaneIds(m) {
  if (m === 'xray') return ['vidXrayOut', 'vidXrayOrig'];
  if (m === 'curtain') return ['vidCurtOut', 'vidCurtOrig'];
  return ['vidSwapOut', 'vidSwapOrig'];
}

/* ================= STAGE PARAMS & GALLERY HELPERS ================= */

const _STAGE_PROMPT_COLLAPSE_CHARS = 110;
const _STAGE_PROMPT_COLLAPSE_LINES = 2;
const _STAGE_PROMPT_EXPANDED_STORAGE_KEY = 'tela.ui.stagePromptExpanded';
const _STAGE_PROMPT_ARROW_SVG_PATH = 'M2.2 1.6 L8.2 5 L2.2 8.4 Z';
const _STAGE_STAR_SVG_PATH = 'M12 2.2l3.12 6.32 6.98 1.01-5.05 4.92 1.19 6.95L12 18.12 5.76 21.4l1.19-6.95L1.9 9.53l6.98-1.01L12 2.2z';

function _readStagePromptExpandedStore() {
  try {
    const raw = localStorage.getItem(_STAGE_PROMPT_EXPANDED_STORAGE_KEY);
    if (!raw) return {};
    const parsed = JSON.parse(raw);
    return (parsed && typeof parsed === 'object') ? parsed : {};
  } catch {
    return {};
  }
}

function _loadStagePromptExpanded(kind) {
  if (stagePromptExpandedByTask && typeof stagePromptExpandedByTask[kind] === 'boolean') {
    return stagePromptExpandedByTask[kind];
  }
  const store = _readStagePromptExpandedStore();
  const saved = typeof store[kind] === 'boolean' ? store[kind] : false;
  if (stagePromptExpandedByTask && typeof stagePromptExpandedByTask === 'object') {
    stagePromptExpandedByTask[kind] = saved;
  }
  return saved;
}

function _saveStagePromptExpanded(kind, val) {
  const next = !!val;
  if (stagePromptExpandedByTask && typeof stagePromptExpandedByTask === 'object') {
    stagePromptExpandedByTask[kind] = next;
  }
  try {
    const store = _readStagePromptExpandedStore();
    store[kind] = next;
    localStorage.setItem(_STAGE_PROMPT_EXPANDED_STORAGE_KEY, JSON.stringify(store));
  } catch {}
}

function _starSvg(filled, size = 14, onThumb = false) {
  const sw = onThumb ? '1.9' : '2.1';
  const fill = filled ? 'currentColor' : 'none';
  return `<svg class="star-ico" width="${size}" height="${size}" viewBox="0 0 24 24" aria-hidden="true"><path d="${_STAGE_STAR_SVG_PATH}" fill="${fill}" stroke="currentColor" stroke-width="${sw}" stroke-linejoin="round" stroke-linecap="round"/></svg>`;
}

function _joinDot(parts) {
  return parts.filter(Boolean).join(' · ');
}

function _isStageOff(val) {
  const low = String(val || '').trim().toLowerCase();
  return !low || low === 'off' || low === 'none';
}

function _isStageUnset(val) {
  const low = String(val || '').trim().toLowerCase();
  return !low || low === 'off' || low === 'none' || low === 'auto';
}

function _formatMpTag(raw) {
  if (raw === undefined || raw === null || raw === '') return '';
  const s = String(raw).trim();
  return s.toLowerCase().endsWith('mp') ? s.toUpperCase() : `${s}MP`;
}

function _formatScaleTag(raw) {
  if (raw === undefined || raw === null || raw === '') return '';
  const n = Number(raw);
  return Number.isFinite(n) ? `${n}×` : String(raw).trim();
}

function _cleanAspectTag(raw) {
  const s = String(raw || '').trim();
  return (s && s.toLowerCase() !== 'auto') ? s : '';
}

function _formatStageParamValHtml(val) {
  return esc(val)
    .replace(/([_/])/g, '$1<wbr>')
    .replace(/(\.[A-Za-z]{2,})/g, '<wbr>$1');
}

function _formatMinSecZh(m, s) {
  const min = Number(m) || 0;
  const sec = Number(s) || 0;
  return sec > 0 ? `${min}分${sec}秒` : `${min}分`;
}

function _formatElapsedCompact(sec, fallbackTxt = '') {
  const n = Number(sec || 0);
  if (Number.isFinite(n) && n > 0) {
    if (n < 10 && !Number.isInteger(n)) return `${n.toFixed(1)}秒`;
    const total = Math.round(n);
    const h = Math.floor(total / 3600);
    const m = Math.floor((total % 3600) / 60);
    const s = total % 60;
    if (h > 0) return m > 0 ? `${h}小时${m}分` : (s > 0 ? `${h}小时${s}秒` : `${h}小时`);
    if (m > 0) return _formatMinSecZh(m, s);
    return `${s}秒`;
  }
  const raw = String(fallbackTxt || '').trim();
  if (!raw) return '';
  const hm = raw.match(/(\d+)\s*小时\s*(\d+)\s*分/);
  if (hm) return Number(hm[2]) > 0 ? `${Number(hm[1])}小时${Number(hm[2])}分` : `${Number(hm[1])}小时`;
  const ms = raw.match(/(\d+)\s*分\s*(\d+)\s*秒/) || raw.match(/(\d+)\s*m\s*(\d+)\s*s/i);
  if (ms) return _formatMinSecZh(ms[1], ms[2]);
  const ss = raw.match(/^(\d+(?:\.\d+)?)\s*秒$/);
  if (ss) {
    const v = Number(ss[1]);
    if (Number.isFinite(v) && v > 0) {
      return (v < 10 && !Number.isInteger(v)) ? `${v.toFixed(1)}秒` : `${Math.round(v)}秒`;
    }
  }
  return raw;
}

function _formatCreatedAtCompact(it, shortMonthDay = true) {
  const iso = String(it?.created_at || it?.meta?.created_at || '').trim();
  if (iso.length >= 16) {
    const norm = iso.replace('T', ' ');
    return shortMonthDay ? norm.slice(5, 16) : norm.slice(0, 16);
  }
  return String(it?.time_str || '').trim();
}

function _formatStageStepsCompact(p) {
  if (!p || typeof p !== 'object') return '';
  const st = p.steps;
  const knots = String(p.knots || '').trim();
  if ((st === 0 || st === '0' || st == null || st === '') && knots) {
    const cnt = knots.split(/[\s,，]+/).filter(Boolean).length;
    if (cnt >= 2) return `${cnt - 1}步(Sigmas)`;
  }
  if (st === undefined || st === null || st === '') return '';
  const n = Number(st);
  return Number.isFinite(n) ? (n > 0 ? `${n}步` : '') : String(st);
}

function _formatStageLoraText(meta, p) {
  const entries = [];
  const pushLora = (rawName, rawStrength) => {
    const name = String(rawName || '').trim();
    if (_isStageUnset(name)) return;
    let suffix = '';
    if (rawStrength !== undefined && rawStrength !== null && String(rawStrength).trim() !== '') {
      const n = Number(rawStrength);
      if (Number.isFinite(n)) {
        const txt = Number.isInteger(n) ? n.toFixed(1) : String(n);
        suffix = ` · (${txt}x)`;
      }
    }
    entries.push(`${name}${suffix}`);
  };
  const mLora = String(meta?.lora || '').trim();
  const primaryLora = !_isStageUnset(mLora) ? mLora : String(p?.lora || '').trim();
  pushLora(primaryLora, p?.lora_strength ?? meta?.lora_strength);
  pushLora(p?.lora2, p?.lora2_strength);
  if (Array.isArray(p?.extra_loras)) {
    p.extra_loras.forEach(item => {
      if (item && typeof item === 'object') pushLora(item.file, item.strength);
    });
  }
  return entries.join(' + ');
}

function _resolveStageCheckpoint(meta, p) {
  for (const raw of [meta?.checkpoint, p?.checkpoint]) {
    const s = String(raw || '').trim();
    if (s && s.toLowerCase() !== 'auto') return s;
  }
  return '';
}

function _formatStageUpscalerCompact(meta, p) {
  const raw = String(p?.upscaler || meta?.upscaler_family || meta?.upscaler || '').trim();
  if (_isStageOff(raw)) return '';
  return _joinDot([raw, _formatScaleTag(p?.upscaler_scale ?? p?.scale ?? meta?.scale)]);
}

function _formatStageLatentUpscalerCompact(meta, p) {
  const raw = String(p?.latent_upscaler ?? meta?.latent_upscaler ?? '').trim();
  if (_isStageOff(raw)) return '';
  const mode = String(p?.latent_upscaler_mode || '').trim();
  const sizeOrScale = String(p?.latent_upscaler_size || '').trim() || _formatScaleTag(p?.latent_upscaler_scale);
  const parts = [raw, mode, sizeOrScale];
  if (mode === 'refine') {
    const dn = p?.latent_upscaler_denoise;
    if (dn !== undefined && dn !== null && dn !== '') parts.push(`denoise=${dn}`);
  } else if (mode === 'split') {
    const s1 = Number(p?.latent_upscaler_s1 || 0);
    const s2 = Number(p?.latent_upscaler_s2 || 0);
    if (s1 > 0 || s2 > 0) parts.push(`s1=${s1}/s2=${s2}`);
    const sig = p?.latent_upscaler_split_sigma;
    if (sig !== undefined && sig !== null && sig !== '') parts.push(`sigma=${sig}`);
  }
  return _joinDot(parts).replace(/(\d+(?:\.\d+)?)x\b/g, '$1×');
}

function _formatStageSize(it, meta, p) {
  const fin = String(
    meta?.size
    || ((it?.width && it?.height) ? `${it.width}x${it.height}` : '')
    || (p?.size && p.size !== 'auto' ? p.size : '')
  ).trim();
  const base = String(meta?.base_size || '').trim();
  return (base && fin && base !== fin) ? `${base}→${fin}` : fin;
}

function _isLongStagePrompt(txt) {
  if (!txt) return false;
  return txt.length > _STAGE_PROMPT_COLLAPSE_CHARS || txt.split(/\r?\n/).length > _STAGE_PROMPT_COLLAPSE_LINES;
}

function _summarizeStagePrompt(txt) {
  return String(txt || '').replace(/\s*\r?\n+\s*/g, ' ').replace(/\s{2,}/g, ' ').trim();
}

export function toggleStagePromptExpand(kind) {
  const k = kind || task;
  _saveStagePromptExpanded(k, !_loadStagePromptExpanded(k));
  const it = activeStageItem && activeStageItem.kind === k ? activeStageItem : null;
  renderStageParamsFold(k, it);
}

export function copyStagePrompt(kind) {
  const it = activeStageItem;
  const p = it?.meta?.params || {};
  const txt = String(p.custom_prompt || p.prompt || it?.meta?.prompt || '').trim();
  if (!txt) { toast('当前作品无提示词'); return; }
  const done = () => toast('已复制提示词');
  if (typeof navigator !== 'undefined' && navigator.clipboard?.writeText) {
    navigator.clipboard.writeText(txt).then(done).catch(() => {
      try {
        const ta = document.createElement('textarea');
        ta.value = txt;
        document.body.appendChild(ta);
        ta.select();
        document.execCommand?.('copy');
        ta.remove();
        done();
      } catch {}
    });
  }
}

function _buildStageParamsModel(kind, item) {
  const m = item?.meta && typeof item.meta === 'object' ? item.meta : {};
  const p = m.params && typeof m.params === 'object' ? m.params : {};
  const shortItems = [];
  const longItems = [];
  const push = (k, v, opts = {}) => {
    if (v === undefined || v === null) return;
    const s = String(v).trim();
    if (!s) return;
    const entry = { k, v: s, skipI18nVal: !!opts.skipI18nVal };
    (opts.long || s.length > 36 ? longItems : shortItems).push(entry);
  };

  const created = _formatCreatedAtCompact(item, true);
  const elapsed = _formatElapsedCompact(item.elapsed_sec ?? m.elapsed_sec, item.elapsed_text || m.elapsed_text || '');
  const genRecordLabel = (created && elapsed) ? '生成记录 / 耗时' : (created ? '生成记录' : '耗时');
  const sizeTxt = _formatStageSize(item, m, p);
  const actualSeed = (m.seed != null && Number(m.seed) >= 0)
    ? m.seed
    : (p.seed != null && String(p.seed) !== '' && Number(p.seed) >= 0 ? p.seed : '');
  const seedTag = actualSeed !== '' ? `seed=${actualSeed}` : '';

  push(genRecordLabel, _joinDot([created, elapsed]), { skipI18nVal: true });

  if (kind === 'upscale') {
    push('超分规格', _joinDot([_formatScaleTag(m.scale ?? p.scale), sizeTxt, p.quant ? String(p.quant).toUpperCase() : '']), { skipI18nVal: true });
    push('超分参数', _joinDot([
      p.detail !== undefined && p.detail !== null && p.detail !== '' ? `detail=${p.detail}` : '',
      p.color_fix ? `fix=${p.color_fix}` : '',
      Number(p.tile || 0) > 0 ? `tile=${p.tile}` : '',
      seedTag,
    ]), { skipI18nVal: true });
    const upEng = String(m.upscaler_family || p.upscaler || m.upscaler || '').trim();
    push('超分模型', upEng, { long: upEng.length > 18, skipI18nVal: true });
  } else if (kind === 'video' || kind === 'swap' || kind === 'image') {
    const samplerVal = String(p.sampler || '').trim();
    const sampTxt = _joinDot([
      samplerVal && samplerVal.toLowerCase() !== 'auto' ? samplerVal : '',
      _formatStageStepsCompact(p),
      p.cfg !== undefined && p.cfg !== null && p.cfg !== '' ? `CFG ${p.cfg}` : '',
    ]);

    if (kind === 'video') {
      push('模式', _joinDot([String(p.video_submode || '').trim(), seedTag]), { skipI18nVal: true });
    } else if (kind === 'swap') {
      push('换人引擎', _joinDot([String(p.swap_engine || '').trim(), seedTag]), { skipI18nVal: true });
    } else {
      const cm = String(p.color_match || m.color_match || '').trim();
      push('种子', _joinDot([seedTag, !_isStageOff(cm) ? `色彩还原 ${cm}` : '']));
    }

    const durVal = kind === 'video' ? (m.seconds ?? p.seconds) : (kind === 'swap' ? (m.duration ?? p.duration) : '');
    const mpVal = kind === 'image' ? (p.megapixels ?? m.megapixels) : p.mp;
    const aspectVal = kind === 'image' ? (p.aspect || m.aspect) : p.aspect;
    push('画布', _joinDot([_cleanAspectTag(aspectVal), _formatMpTag(mpVal), sizeTxt, durVal ? `${durVal}s` : '']), { skipI18nVal: true });
    push('采样', sampTxt);
    if (kind !== 'image') push('潜空间二采', _formatStageLatentUpscalerCompact(m, p), { skipI18nVal: true });
    push('像素超分', _formatStageUpscalerCompact(m, p), { skipI18nVal: true });
    push('主模型 DiT', _resolveStageCheckpoint(m, p), { long: true, skipI18nVal: true });
    push('LoRA', _formatStageLoraText(m, p), { long: true, skipI18nVal: true });
    push('文本编码器', String(p.text_encoder || '').trim(), { long: true, skipI18nVal: true });
  }

  const promptTxt = String(p.custom_prompt || p.prompt || m.prompt || '').trim();
  const briefTxt = _joinDot([sizeTxt, seedTag, elapsed]);
  return { shortItems, longItems, promptTxt, briefTxt };
}

function _renderStagePromptBlock(kind, promptTxt) {
  if (!promptTxt) return '';
  const isLong = _isLongStagePrompt(promptTxt);
  const expanded = !isLong || _loadStagePromptExpanded(kind);
  const displayTxt = expanded ? promptTxt : _summarizeStagePrompt(promptTxt);
  const kindEsc = esc(kind);
  const arrowSvg = `<svg class="stage-prompt-arrow${expanded ? ' expanded' : ''}" width="9" height="9" viewBox="0 0 10 10" aria-hidden="true"><path d="${_STAGE_PROMPT_ARROW_SVG_PATH}" fill="currentColor"/></svg>`;
  const lenBadge = isLong ? `<span class="stage-prompt-len" data-i18n-skip>${promptTxt.length}</span>` : '';
  const headLeft = isLong
    ? `<button type="button" class="stage-prompt-toggle" onclick="toggleStagePromptExpand('${kindEsc}')" aria-expanded="${expanded ? 'true' : 'false'}" title="${expanded ? '收起' : '点击展开完整提示词'}">${arrowSvg}<span data-i18n-skip>Prompt</span>${lenBadge}</button>`
    : `<span class="stage-prompt-meta"><span data-i18n-skip>Prompt</span></span>`;
  const textCls = isLong ? (expanded ? 'stage-prompt-text expanded' : 'stage-prompt-text collapsed') : 'stage-prompt-text';
  const clickAttr = (isLong && !expanded) ? ` onclick="toggleStagePromptExpand('${kindEsc}')" title="点击展开完整提示词"` : '';
  return `<div class="stage-param-prompt"><div class="stage-prompt-head">${headLeft}<button type="button" class="btn btn-sm stage-prompt-btn" onclick="copyStagePrompt('${kindEsc}')">复制</button></div><div class="${textCls}" data-i18n-skip${clickAttr}>${esc(displayTxt)}</div></div>`;
}

function _renderStageParamGrid(items, extraCls = '') {
  if (!items.length) return '';
  const cls = extraCls ? `stage-params-grid ${extraCls}` : 'stage-params-grid';
  return `<div class="${cls}">${items.map(it =>
    `<div class="stage-param-item"><div class="sp-k"${it.k === 'LoRA' ? ' data-i18n-skip' : ''}>${esc(it.k)}</div><div class="sp-v"${it.skipI18nVal ? ' data-i18n-skip' : ''}>${_formatStageParamValHtml(it.v)}</div></div>`
  ).join('')}</div>`;
}

export function renderStageParamsFold(kind, item) {
  const fold = document.getElementById(`stParamsFold-${kind}`);
  const briefEl = document.getElementById(`stParamsBrief-${kind}`);
  const bodyEl = document.getElementById(`stParamsBody-${kind}`);
  if (!fold || !bodyEl) return;

  const model = (item && item.meta) ? _buildStageParamsModel(kind, item) : null;
  if (!model || (!model.promptTxt && !model.shortItems.length && !model.longItems.length)) {
    fold.classList?.add('hidden');
    if (briefEl) briefEl.textContent = '';
    bodyEl.innerHTML = '';
    return;
  }

  fold.classList?.remove('hidden');
  if (briefEl) briefEl.textContent = model.briefTxt;
  bodyEl.innerHTML = _renderStagePromptBlock(kind, model.promptTxt)
    + _renderStageParamGrid(model.shortItems)
    + _renderStageParamGrid(model.longItems, 'stage-params-models');
}

export function renderActiveStage() {
  pauseAllStageVideos();
  releaseStageVideos(task);
  const it = activeStageItem;
  if (task === 'swap') {
    const has = !!(it && it.kind === 'swap');
    ['stSwapMedia', 'stSwapDl', 'stSwapLastFrame', 'stSwapToUp', 'stSwapClear'].forEach(id => document.getElementById(id)?.classList.toggle('hidden', !has));
    document.getElementById('stSwapEmpty')?.classList.toggle('hidden', has);
    document.getElementById('stSwapReuse')?.classList.toggle('hidden', !(has && it.meta?.params));
    if (has) {
      const seedTag = (it.meta?.seed != null && Number(it.meta.seed) >= 0) ? `seed=${it.meta.seed}` : '';
      const durTag = it.meta?.duration ? `${it.meta.duration}s` : '';
      document.getElementById('stSwapMeta').textContent = [it.meta?.size || '', durTag, seedTag, it.elapsed_text || '', it.time_str || ''].filter(Boolean).join(' · ');
      document.getElementById('stSwapDl').href = it.url;
      const activeMode = _activeSwapCompareMode();
      const [activeOutId, activeOrigId] = _swapPaneIds(activeMode);
      const outEl = document.getElementById(activeOutId);
      const origEl = document.getElementById(activeOrigId);
      if (outEl) outEl.src = it.url;
      if (origEl) origEl.src = it.orig_url || it.url;
      ['vidSwapOut', 'vidSwapOrig', 'vidCurtOut', 'vidCurtOrig', 'vidXrayOut', 'vidXrayOrig'].forEach(id => {
        if (id !== activeOutId && id !== activeOrigId) releaseVideoEl(document.getElementById(id));
      });
      pauseAllStageVideos();
    } else {
      releaseStageVideos('');
    }
    renderStageParamsFold('swap', has ? it : null);
  } else if (task === 'video') {
    const has = !!(it && it.kind === 'video');
    ['stVidMedia', 'stVidDl', 'stVidLastFrame', 'stVidToUp', 'stVidClear'].forEach(id => document.getElementById(id)?.classList.toggle('hidden', !has));
    document.getElementById('stVidEmpty')?.classList.toggle('hidden', has);
    document.getElementById('stVidReuse')?.classList.toggle('hidden', !(has && it.meta?.params));
    const mv = document.getElementById('vidMainOut');
    if (has) {
      const seedTag = (it.meta?.seed != null && Number(it.meta.seed) >= 0) ? `seed=${it.meta.seed}` : '';
      document.getElementById('stVidMeta').textContent = [it.meta?.size || '', it.meta?.seconds ? `${it.meta.seconds}s` : '', seedTag, it.elapsed_text || '', it.size_mb ? `${it.size_mb}MB` : ''].filter(Boolean).join(' · ');
      document.getElementById('stVidDl').href = it.url;
      if (mv) {
        mv.src = it.url;
        try { mv.pause(); } catch {}
      }
    } else {
      releaseVideoEl(mv);
    }
    renderStageParamsFold('video', has ? it : null);
  } else if (task === 'upscale') {
    const has = !!(it && it.kind === 'upscale');
    ['stUpMedia', 'stUpDl', 'stUpAgain', 'stUpClear'].forEach(id => document.getElementById(id)?.classList.toggle('hidden', !has));
    document.getElementById('stUpEmpty')?.classList.toggle('hidden', has);
    document.getElementById('stUpReuse')?.classList.toggle('hidden', !(has && it.meta?.params));
    if (has) {
      const seedTag = (it.meta?.seed != null && Number(it.meta.seed) >= 0) ? `seed=${it.meta.seed}` : '';
      document.getElementById('stUpMeta').textContent = [it.meta?.upscaler_family || '超分', `${it.meta?.scale || 2}×`, it.meta?.size || '', seedTag, it.elapsed_text || '', it.size_mb ? `${it.size_mb}MB` : ''].filter(Boolean).join(' · ');
      document.getElementById('stUpDl').href = it.url;
    }
    applyUpscaleStageMode(has ? it : null);
    renderStageParamsFold('upscale', has ? it : null);
  } else {
    const has = !!(it && it.kind === 'image');
    document.getElementById('stImgEmpty')?.classList.toggle('hidden', has);
    document.getElementById('stImgMedia')?.classList.toggle('hidden', !has);
    ['stImgToSwap', 'stImgToVid', 'stImgToUp', 'stImgClear', 'stImgDl'].forEach(id => document.getElementById(id)?.classList.toggle('hidden', !has));
    document.getElementById('stImgReuse')?.classList.toggle('hidden', !(has && it.meta?.params));
    if (has) {
      const seedTag = (it.meta?.seed != null && Number(it.meta.seed) >= 0) ? `seed=${it.meta.seed}` : '';
      document.getElementById('stImgMeta').textContent = [it.meta?.size || '', it.meta?.used_h3_image_dit ? 'H3-Image' : '单帧', seedTag, it.elapsed_text || '', it.size_mb ? `${it.size_mb}MB` : ''].filter(Boolean).join(' · ');
      document.getElementById('stImgDl').href = it.url;
      document.getElementById('imgMainOut').src = it.url;
    }
    renderStageParamsFold('image', has ? it : null);
  }
}

export function handoffActiveToUpscale() {
  if (!activeStageItem || !activeStageItem.path) return toast('请先选择一个已生成的成片');
  state.upscale.inputPath = activeStageItem.path;
  state.upscale.inputUrl = activeStageItem.url;
  state.upscale.inputName = activeStageItem.name || _shotBaseName(activeStageItem.path);
  state.upscale.inputMediaType = /\.(png|jpe?g|webp)$/i.test(state.upscale.inputName) ? 'image' : 'video';
  state.upscale.inputMeta = (activeStageItem.width && activeStageItem.height) ? { width: activeStageItem.width, height: activeStageItem.height } : null;
  renderUpscaleDrops();
  setTask('upscale');
  toast('已载入至「高清超分」，可立即开始 2×/4× 超分');
}

export function selectGalleryByName(rel) {
  const g = (galleryItems || []).find(x => (x.rel || x.name) === rel || x.name === rel);
  if (g) selectGalleryItem(g);
}

export function setGalPage(val, isDelta = false) {
  const cur = galPageByTask[task] || 1;
  galPageByTask[task] = isDelta ? (cur + Number(val || 0)) : Number(val || 1);
  renderGallery();
}

export function renderGallery() {
  const row = document.getElementById('galRow');
  if (!row) return;
  const i18n = _sgGetI18n();
  const pager = document.getElementById('galPager');
  const pInfo = document.getElementById('galPageInfo');
  const pPrev = document.getElementById('galPrevBtn');
  const pNext = document.getElementById('galNextBtn');
  const titles = { swap: '最近换人', video: '最近视频', image: '最近生图', upscale: '最近超分' };
  const empties = {
    swap: '暂无换人作品，生成后会自动展示在这里',
    video: '暂无视频作品，生成后会自动展示在这里',
    image: '暂无生图作品，生成后会自动展示在这里',
    upscale: '暂无超分作品，超分完成后会自动展示在这里'
  };
  const titleEl = document.getElementById('galTitle');
  if (titleEl) titleEl.textContent = `${titles[task] || '最近作品'}（点击回看 / 复用参数）`;
  const allKindList = (galleryItems || []).filter(g => g.kind === task);
  const starCount = allKindList.filter(g => !!g.starred).length;
  const starFilterBtn = document.getElementById('galStarFilterBtn');
  if (starFilterBtn) {
    starFilterBtn.classList?.toggle('active', !!galStarredOnly);
    const countTxt = starCount > 0 ? ` (${starCount})` : '';
    starFilterBtn.innerHTML = `${_starSvg(!!galStarredOnly || starCount > 0, 13, false)}<span>仅看收藏${countTxt}</span>`;
  }
  const list = allKindList.filter(g => !galStarredOnly || !!g.starred);
  if (!list.length) {
    const emptyTxt = galStarredOnly ? '暂无已收藏作品' : (empties[task] || '暂无历史作品，生成后会自动展示在这里');
    row.innerHTML = `<div class="sub" style="grid-column:1/-1;text-align:center;padding:14px;">${emptyTxt}</div>`;
    pager?.classList?.add('hidden');
    return;
  }
  const total = list.length;
  const totalPages = Math.max(1, Math.ceil(total / GAL_PAGE_SIZE));
  const curPage = Math.max(1, Math.min(totalPages, Number(galPageByTask[task]) || 1));
  galPageByTask[task] = curPage;
  const slice = list.slice((curPage - 1) * GAL_PAGE_SIZE, curPage * GAL_PAGE_SIZE);
  if (pager) pager.classList?.toggle('hidden', totalPages <= 1);
  if (pInfo) pInfo.textContent = i18n.text(`${curPage} / ${totalPages} · 共 ${total} 项`);
  if (pPrev) pPrev.disabled = curPage <= 1;
  if (pNext) pNext.disabled = curPage >= totalPages;

  const tagMap = { swap: '换人', video: '视频', image: '图片', upscale: '超分' };
  row.innerHTML = slice.map(g => {
    const key = g.rel || g.name;
    const isAct = activeStageItem && activeStageItem.kind === g.kind && ((activeStageItem.rel || activeStageItem.name) === key);
    const isStar = !!g.starred;
    const orientCls = g.orientation === 'portrait' ? 'gal-portrait' : (g.orientation === 'square' ? 'gal-square' : 'gal-landscape');
    const thumbUrl = g.thumb_url || buildThumbUrl(g.url, g.mtime || '', 360);
    return `
    <div class="gal-card ${isAct ? 'active' : ''} ${isStar ? 'starred' : ''}" data-rel="${esc(key)}" onclick="selectGalleryByName(this.dataset.rel)">
      <div class="gal-th ${orientCls}">
        <img loading="lazy" src="${esc(thumbUrl)}" data-fallback-src="${esc(g.url)}" onerror="onThumbImgError(this)" />
        <button type="button" class="gal-star ${isStar ? 'on' : ''}" title="${isStar ? '取消收藏' : '收藏'}" data-kind="${esc(g.kind)}" data-rel="${esc(key)}" data-name="${esc(g.name)}" onclick="toggleGalleryStar(this.dataset.kind,this.dataset.rel,this.dataset.name,event)">${_starSvg(isStar, 11, true)}</button>
        ${g.elapsed_text ? `<span class="gal-elapsed" data-i18n-skip>${esc(g.elapsed_text)}</span>` : ''}
        <span class="gal-t">${tagMap[g.kind] || g.kind}</span>
        <button class="gal-x" title="删除作品" data-kind="${esc(g.kind)}" data-name="${esc(g.name)}" data-rel="${esc(key)}" onclick="event.stopPropagation();deleteGallery(this.dataset.kind,this.dataset.name,this.dataset.rel)">×</button>
      </div>
      <div data-i18n-skip class="gal-n mono" title="${esc(key)}">${esc(key)}</div>
    </div>`;
  }).join('');
}

export async function deleteGallery(kind, name, rel = '') {
  const disp = rel || name;
  const i18n = _sgGetI18n();
  if (!confirm(i18n.text('确定删除作品 ' + i18n.protect(disp) + '？'))) return;
  try {
    await callApiJson('/api/gallery/delete', { method: 'POST', body: JSON.stringify({ kind, name, rel: rel || name }) });
    if (activeStageItem && ((activeStageItem.rel || activeStageItem.name) === disp)) activeStageItem = null;
    await loadGallery();
    renderActiveStage();
    toast('已删除');
  } catch (err) { toast(err.message); }
}

export async function extractLastFrameToVideo(kindArg = '', relArg = '') {
  const kind = kindArg || activeStageItem?.kind || '';
  const rel = relArg || activeStageItem?.rel || activeStageItem?.name || '';
  if (!['video', 'swap'].includes(kind) || !rel) {
    return toast('请先选择一个已生成的视频作品');
  }
  try {
    toast('正在提取视频最后一帧...');
    const res = await callApiJson('/api/extract-last-frame', {
      method: 'POST',
      body: JSON.stringify({ kind, rel, name: rel })
    });
    invokeAction('closeTaskDrawer');
    const prevVidLora = state.video.lora;
    if (state.video.submode === 'fl2va') {
      state.video.firstPath = res.path;
      state.video.firstUrl = res.url;
      state.video.firstName = res.name;
      state.video.firstMeta = null;
    } else {
      state.video.singlePath = res.path;
      state.video.singleUrl = res.url;
      state.video.singleName = res.name;
      state.video.singleMeta = null;
      setVidSubmode('standard');
      if (prevVidLora && prevVidLora !== 'auto' && prevVidLora !== 'none') {
        const mapped = _findSameFamilyLoraForRole(prevVidLora, inferVideoTargetRoleJs());
        if (mapped) syncVidField('lora', mapped, { silent: true });
      }
    }
    setTask('video');
    renderVidDrops();
    const frameMeta = (res.width && res.height)
      ? { probed: true, width: res.width, height: res.height, suggested_aspect: _classifyRatioJs(res.width, res.height) }
      : null;
    applySuggestedMediaAspect('video', frameMeta, res.url);
    invokeAction('schedulePreview', true);
    toast('已提取视频尾帧并设为下一段视频首帧');
  } catch (err) {
    toast(err.message);
  }
}

export function handoffImage(dest) {
  if (!activeStageItem || activeStageItem.kind !== 'image' || !activeStageItem.path) return;
  if (dest === 'swap') {
    state.swap.rolePath = activeStageItem.path;
    state.swap.roleUrl = activeStageItem.url;
    state.swap.roleName = activeStageItem.name;
    renderSwapDrops();
    setTask('swap');
    toast('已将此图直接设为「视频换人」角色图');
  } else {
    state.video.singlePath = activeStageItem.path;
    state.video.singleUrl = activeStageItem.url;
    state.video.singleName = activeStageItem.name;
    state.video.singleMeta = (activeStageItem.width && activeStageItem.height)
      ? { probed: true, width: activeStageItem.width, height: activeStageItem.height, suggested_aspect: activeStageItem.aspect }
      : null;
    setVidSubmode('standard');
    renderVidDrops();
    setTask('video');
    applySuggestedMediaAspect('video', state.video.singleMeta, activeStageItem.url);
    toast('已将此图直接设为「视频生成」首帧图');
  }
}

export function reuseActiveStageMeta() {
  const p = activeStageItem?.meta?.params;
  if (!p) return toast('该作品无保存的参数元数据');
  applyMetaParamsToWorkspace(activeStageItem.kind, p);
  toast('已从 .meta.json 完整恢复该作品参数');
}

/* ================= WORKSPACE PARAMETER REPLAY (WITH SCHEMA MIGRATION) ================= */

export function applyMetaParamsToWorkspace(kind, rawParams) {
  const p = SchemaMigrator.migrateWorkspaceObject(rawParams);
  if (!p || !['video', 'image', 'swap', 'upscale'].includes(kind)) return;
  if (task !== kind) setTask(kind);
  const _restoreUploadUrl = (pathStr) => {
    const s = String(pathStr || '').trim();
    const bn = _shotBaseName(s);
    if (!bn) return '';
    if (/[\\/]uploads[\\/]/i.test(s)) return '/outputs/uploads/' + encodeURIComponent(bn);
    const outM = s.match(/[\\/]outputs[\\/](videos|swaps|images|upscales)[\\/](.+)$/i);
    if (outM) return '/outputs/' + outM[1].toLowerCase() + '/' + outM[2].replace(/\\/g, '/').split('/').map(encodeURIComponent).join('/');
    return '';
  };
  const _guessMediaType = (pathStr) => {
    const low = String(pathStr || '').toLowerCase();
    if (/\.(mp4|mov|mkv|webm|avi)$/.test(low)) return 'video';
    if (/\.(wav|mp3|m4a|flac|ogg|aac)$/.test(low)) return 'audio';
    return 'image';
  };
  if (p.out_name != null) syncBatchField('outName', p.out_name);

  if (kind === 'upscale') {
    const prevUpPath = state.upscale.inputPath;
    state.upscale.inputPath = p.input_path || '';
    state.upscale.inputName = _shotBaseName(p.input_path);
    state.upscale.inputUrl = _restoreUploadUrl(p.input_path);
    state.upscale.inputMediaType = p.input_path ? _guessMediaType(p.input_path) : '';
    if (p.input_path !== prevUpPath) state.upscale.inputMeta = null;
    renderUpscaleDrops();
    if (p.upscaler) syncUpscaleField('upscaler', p.upscaler);
    if (p.scale != null) syncUpscaleField('scale', p.scale);
    if (p.quant) syncUpscaleField('quant', p.quant);
    if (p.detail != null) syncUpscaleField('detail', p.detail);
    if (p.interval != null) syncUpscaleField('interval', p.interval);
    if (p.color_fix) syncUpscaleField('colorFix', p.color_fix);
    if (p.batch_size != null) syncUpscaleField('batchSize', p.batch_size);
    if (p.overlap != null) syncUpscaleField('overlap', p.overlap);
    if (p.tile != null) syncUpscaleField('tile', p.tile);
    if (p.tile_overlap != null) syncUpscaleField('tileOverlap', p.tile_overlap);
    if (p.noise != null) syncUpscaleField('noise', p.noise);
    if (p.crf != null && document.getElementById('puCrf')) document.getElementById('puCrf').value = p.crf;
    _sgSetIfOpt('puPixFmt', p.pix_fmt || 'yuv420p', 'yuv420p');
    if (p.seed != null && document.getElementById('puSeed')) document.getElementById('puSeed').value = p.seed;
    if (p.extra_args != null && document.getElementById('puExtra')) document.getElementById('puExtra').value = p.extra_args;
    invokeAction('schedulePreview', true);
    return;
  }

  if (kind === 'video') {
    const prevS = state.video.singlePath;
    state.video.singlePath = p.ref_image || '';
    state.video.singleName = _shotBaseName(p.ref_image);
    state.video.singleUrl = p.ref_image ? ((p.ref_image === prevS && state.video.singleUrl) ? state.video.singleUrl : _restoreUploadUrl(p.ref_image)) : '';
    state.video.multiItems = Array.isArray(p.ref_items)
      ? p.ref_items.filter(Boolean).map(rp => ({ path: rp, url: _restoreUploadUrl(rp), name: _shotBaseName(rp), media_type: _guessMediaType(rp) }))
      : [];
    renderVidMultiList();
    const prevC = state.video.canvasPath;
    state.video.canvasPath = p.canvas_path || '';
    state.video.canvasName = _shotBaseName(p.canvas_path);
    state.video.canvasUrl = p.canvas_path ? ((p.canvas_path === prevC && state.video.canvasUrl) ? state.video.canvasUrl : _restoreUploadUrl(p.canvas_path)) : '';
    const prevM = state.video.maskPath;
    state.video.maskPath = p.mask_path || '';
    state.video.maskName = _shotBaseName(p.mask_path);
    state.video.maskUrl = p.mask_path ? ((p.mask_path === prevM && state.video.maskUrl) ? state.video.maskUrl : _restoreUploadUrl(p.mask_path)) : '';
    const prevDub = state.video.dubPath;
    state.video.dubPath = p.dub_video || '';
    state.video.dubName = _shotBaseName(p.dub_video);
    state.video.dubUrl = p.dub_video ? ((p.dub_video === prevDub && state.video.dubUrl) ? state.video.dubUrl : _restoreUploadUrl(p.dub_video)) : '';
    if (p.dub_video !== prevDub) state.video.dubMeta = null;
    const prevExt = state.video.extendPath;
    state.video.extendPath = p.extend_clip || '';
    state.video.extendName = _shotBaseName(p.extend_clip);
    state.video.extendUrl = p.extend_clip ? ((p.extend_clip === prevExt && state.video.extendUrl) ? state.video.extendUrl : _restoreUploadUrl(p.extend_clip)) : '';
    if (p.extend_clip !== prevExt) state.video.extendMeta = null;
    state.video.audioPath = p.audio_file || '';
    state.video.audioName = _shotBaseName(p.audio_file);
    const pvAudBtn = document.getElementById('pvAudioBtn');
    if (pvAudBtn) pvAudBtn.textContent = state.video.audioName || '选择外部音频文件';
    if (p.first_frame != null) {
      const prevF = state.video.firstPath;
      state.video.firstPath = p.first_frame || '';
      state.video.firstName = _shotBaseName(p.first_frame);
      state.video.firstUrl = p.first_frame ? ((p.first_frame === prevF && state.video.firstUrl) ? state.video.firstUrl : _restoreUploadUrl(p.first_frame)) : '';
    }
    if (p.last_frame != null) {
      const prevL = state.video.lastPath;
      state.video.lastPath = p.last_frame || '';
      state.video.lastName = _shotBaseName(p.last_frame);
      state.video.lastUrl = p.last_frame ? ((p.last_frame === prevL && state.video.lastUrl) ? state.video.lastUrl : _restoreUploadUrl(p.last_frame)) : '';
    }
    if (p.video_submode != null || p.ref_image != null || p.canvas_path != null || p.dub_video != null || p.extend_clip != null) {
      const allowedSubs = ['standard', 'multiref', 'fl2va', 'inpaint', 'shots', 'extend', 'dub'];
      const sub = allowedSubs.includes(p.video_submode) ? p.video_submode : (p.dub_video ? 'dub' : (p.extend_clip ? 'extend' : 'standard'));
      setVidSubmode(sub);
    }
    syncExtendField('frames', p.extend_frames ?? p.extendFrames ?? 0);
    syncExtendField('at', p.extend_at ?? p.extendAt ?? '');
    syncExtendField('noAudio', !!(p.extend_no_audio ?? p.extendNoAudio));
    syncExtendField('soft', !!(p.extend_soft ?? p.extendSoft));
    if (Array.isArray(p.shots) && p.shots.length) {
      state.video.shots = p.shots.map(s => ({
        ...s,
        first_name: s.first_name || _shotBaseName(s.first_frame),
        last_name: s.last_name || _shotBaseName(s.last_frame),
        first_url: s.first_url || _restoreUploadUrl(s.first_frame),
        last_url: s.last_url || _restoreUploadUrl(s.last_frame),
      }));
      const hasRm = state.video.shots.some(s => (Array.isArray(s.refmod) && s.refmod.length) || (typeof s.refmod === 'string' && s.refmod.trim()));
      setShotsMode(hasRm ? 'refmod' : 'frames', { silent: true });
    }
    if (typeof p.shots_follow_first === 'boolean') syncShotsFollowFirst(p.shots_follow_first);
    if (typeof p.shots_split_export === 'boolean') syncShotsSplitExport(p.shots_split_export);
    renderVidDrops();
    renderInpaintDrops('video');
    if (p.denoise != null) syncInpaintField('video', 'denoise', p.denoise);
    if (p.mask_grow != null) syncInpaintField('video', 'maskGrow', p.mask_grow);
    if (p.mask_feather != null) syncInpaintField('video', 'maskFeather', p.mask_feather);
    if (p.mask_invert != null) syncInpaintField('video', 'maskInvert', !!p.mask_invert);
    if (p.diff_diffusion != null) syncInpaintField('video', 'diffDiffusion', p.diff_diffusion);
    if (p.facefix != null) syncInpaintField('video', 'facefix', !!p.facefix);
    state.video.refmods = _normalizeRefmodItems(p.refmods || []);
    renderRefmodLists('video');
    if (p.prompt != null) syncVidField('prompt', p.prompt);
    if (p.size) {
      const pair = _parseSizePairJs(p.size, 2560);
      if (pair) { state.video.customW = pair[0]; state.video.customH = pair[1]; }
    }
    if (p.aspect) syncVidField('aspect', p.aspect);
    if (p.mp) syncVidField('mp', p.mp);
    if (p.seconds) {
      const s = String(p.seconds);
      if (['2.5', '3', '5', '10', '15', '20', '30', '45', '60', '90', '120'].includes(s)) onVidDurPreset('p', s);
      else { onVidDurPreset('p', 'custom'); syncVidField('seconds', p.seconds, { keepCustom: true }); }
    }
    if (p.audio_mode) syncVidField('audio', p.audio_mode);
    if (p.keep_raw_prompt != null) document.getElementById('pvKeepRaw').checked = !!p.keep_raw_prompt;
    if (p.prompt_neg != null) document.getElementById('pvNeg').value = p.prompt_neg;
    _sgSetIfOpt('pvCkpt', p.checkpoint || 'auto', 'auto');
    _sgSetIfOpt('pvTextEnc', p.text_encoder || '', '');
    _sgSetIfOpt('pvDitQuant', p.dit_quant || 'auto', 'auto');
    _sgSetIfOpt('pvAttnQuant', p.attn_quant || 'auto', 'auto');
    _sgSetIfOpt('pvVaeEnc', p.vae_enc_quant || 'auto', 'auto');
    _sgSetIfOpt('pvVaeDec', p.vae_dec_quant || 'int8', 'int8');
    _sgSetIfOpt('pvRefCache', p.ref_cache || 'off', 'off');
    _sgSetIfOpt('pvLoraMode', p.lora_mode || 'auto', 'auto');
    _sgSetIfOpt('pvLora2', p.lora2 || '', '');
    if (p.lora2_strength != null) document.getElementById('pvLora2Str').value = p.lora2_strength;
    state.video.extraLoras = Array.isArray(p.extra_loras) ? p.extra_loras.map(x => ({ ...x })) : [];
    renderExtraLoras('video');
    _sgSetIfOpt('pvDwd', p.dwd_adapter || '', '');
    refreshCompatibilitySelects();
    if (p.lora != null) {
      const lEl = document.getElementById('pvLora');
      const okL = !lEl || [...lEl.options].some(o => o.value === p.lora);
      syncVidField('lora', okL ? p.lora : 'auto', { skipAlign: true });
    }
    if (p.lora_strength != null) syncVidField('loraStr', p.lora_strength);
    _sgSetIfOpt('pvSampler', p.sampler || 'auto', 'auto');
    document.getElementById('pvSteps').value = p.knots ? 0 : (p.steps ?? 0);
    document.getElementById('pvKnots').value = p.knots || '';
    document.getElementById('pvShift').value = p.shift || '';
    document.getElementById('pvCfg').value = p.cfg ?? 1.0;
    document.getElementById('pvNegWrap').classList.toggle('hidden', Number(p.cfg || 1) <= 1);
    document.getElementById('pvSpark').value = p.spark_mode || 'auto';
    document.getElementById('pvTau').value = p.spark_tau ?? '';
    document.getElementById('pvWarm').value = p.spark_warmup ?? '';
    document.getElementById('pvMinRows').value = p.spark_min_rows ?? '';
    document.getElementById('pvStepCache').value = p.step_cache || 'off';
    const wm = p.window_mode || 'auto';
    document.getElementById('pvWinMode').value = wm;
    document.getElementById('pvWinManualRow').classList.toggle('hidden', wm !== 'manual');
    if (p.window_frames) document.getElementById('pvWinF').value = p.window_frames;
    if (p.window_overlap) document.getElementById('pvWinO').value = p.window_overlap;
    _sgSetIfOpt('pvWinBlend', p.window_blend || 'auto', 'auto');
    _sgSetIfOpt('pvWinRope', p.window_rope || 'local', 'local');
    if (p.crf != null) document.getElementById('pvCrf').value = p.crf;
    _sgSetIfOpt('pvPixFmt', p.pix_fmt || 'yuv420p', 'yuv420p');
    _sgSetIfOpt('pvCudaGraph', p.cuda_graph || 'auto', 'auto');
    _sgSetIfOpt('pvRefVlmDrop', p.ref_vlm_drop || 'auto', 'auto');
    if (p.seed != null) document.getElementById('pvSeed').value = p.seed;
    _sgApplyChainedUpscaleParams('video', p, true);
    _sgApplyLatentUpscaleParams('video', 'pv', p);
    syncSparkReblockReuse('video', p.spark_reblock_reuse || 'on');
    state.video.dials = Array.isArray(p.dials) ? p.dials.map(x => ({ ...x })) : [];
    renderDialList('video');
    syncControlField('video', 'controlnet', p.controlnet || 'off');
    _sgApplyV0521Fields('pv', p);
    if (p.extra_args != null) document.getElementById('pvExtra').value = p.extra_args;
    activeRecipeId = '';
    state.video.proCustomized = true;
    invokeAction('renderRecipePills');
    updateBeginnerSyncBanner();
    syncAllSearchSelects();
    drawSig();
    invokeAction('schedulePreview', true);
    return;
  }

  if (kind === 'image') {
    const imgRefs = Array.isArray(p.ref_images) ? p.ref_images.filter(Boolean) : (p.ref_image ? [p.ref_image] : []);
    state.image.refs = imgRefs.map(rp => ({ path: rp, url: _restoreUploadUrl(rp), name: _shotBaseName(rp) }));
    renderImgRefList();
    state.image.canvasPath = p.canvas_path || '';
    state.image.canvasName = _shotBaseName(p.canvas_path);
    state.image.canvasUrl = _restoreUploadUrl(p.canvas_path);
    state.image.maskPath = p.mask_path || '';
    state.image.maskName = _shotBaseName(p.mask_path);
    state.image.maskUrl = _restoreUploadUrl(p.mask_path);
    renderInpaintDrops('image');
    if (p.image_submode != null || p.canvas_path != null) {
      setImgSubmode(['standard', 'inpaint'].includes(p.image_submode) ? p.image_submode : 'standard');
    }
    if (p.denoise != null) syncInpaintField('image', 'denoise', p.denoise);
    if (p.mask_grow != null) syncInpaintField('image', 'maskGrow', p.mask_grow);
    if (p.mask_feather != null) syncInpaintField('image', 'maskFeather', p.mask_feather);
    if (p.mask_invert != null) syncInpaintField('image', 'maskInvert', !!p.mask_invert);
    if (p.diff_diffusion != null) syncInpaintField('image', 'diffDiffusion', p.diff_diffusion);
    if (p.facefix != null) syncInpaintField('image', 'facefix', !!p.facefix);
    state.image.refmods = _normalizeRefmodItems(p.refmods || []);
    renderRefmodLists('image');
    if (p.prompt != null) syncImgField('prompt', p.prompt);
    if (p.size) {
      const pair = _parseSizePairJs(p.size, 6144);
      if (pair) { state.image.customW = pair[0]; state.image.customH = pair[1]; }
    }
    if (p.aspect) syncImgField('aspect', p.aspect);
    if (p.megapixels) syncImgField('mp', p.megapixels);
    if (p.keep_raw_prompt != null) document.getElementById('piKeepRaw').checked = !!p.keep_raw_prompt;
    _sgSetIfOpt('piCkpt', p.checkpoint || 'auto', 'auto');
    _sgSetIfOpt('piImgVae', p.image_vae || 'auto', 'auto');
    _sgSetIfOpt('piTextEnc', p.text_encoder || '', '');
    updateImgEngineBadge();
    refreshCompatibilitySelects();
    if (p.lora != null) {
      const lEl = document.getElementById('piLora');
      const okL = !lEl || [...lEl.options].some(o => o.value === p.lora);
      syncImgField('lora', okL ? p.lora : 'none');
    }
    if (p.lora_strength != null) syncImgField('loraStr', p.lora_strength);
    state.image.extraLoras = Array.isArray(p.extra_loras) ? p.extra_loras.map(x => ({ ...x })) : [];
    renderExtraLoras('image');
    if (p.steps != null) document.getElementById('piSteps').value = p.steps;
    if (p.cfg != null) document.getElementById('piCfg').value = p.cfg;
    if (p.seed != null) document.getElementById('piSeed').value = p.seed;
    _sgApplyChainedUpscaleParams('image', p, false);
    syncImgField('colorMatch', p.color_match || 'off');
    _sgApplyV0521Fields('pi', p);
    if (p.extra_args != null) document.getElementById('piExtra').value = p.extra_args;
    syncAllSearchSelects();
    invokeAction('schedulePreview', true);
    return;
  }

  // swap
  const prevGuide = state.swap.vidPath;
  state.swap.rolePath = p.role_image || '';
  state.swap.roleName = _shotBaseName(p.role_image);
  state.swap.roleUrl = _restoreUploadUrl(p.role_image);
  state.swap.vidPath = p.guide_video || '';
  state.swap.vidName = _shotBaseName(p.guide_video);
  state.swap.vidUrl = _restoreUploadUrl(p.guide_video);
  if (p.guide_video !== prevGuide) state.swap.vidMeta = null;
  const rawExtra = Array.isArray(p.extra_ref_images) ? p.extra_ref_images.filter(Boolean) : [];
  const rawRoles = Array.isArray(p.extra_ref_roles) ? p.extra_ref_roles : [];
  const knownRoles = new Set(['outfit', 'prop', 'bg', 'symbol', 'face', 'other']);
  state.swap.extraRefs = rawExtra.map((rp, idx) => {
    const r = String(rawRoles[idx] || 'outfit').trim() || 'outfit';
    const isKnown = knownRoles.has(r);
    const url = _restoreUploadUrl(rp);
    return {
      path: rp,
      url,
      thumbUrl: buildThumbUrl(url, '', 360),
      name: _shotBaseName(rp),
      role: isKnown ? r : 'custom',
      customRole: isKnown ? '' : r,
    };
  });
  state.swap.maskPath = p.ref_mask || '';
  const psMaskBtn = document.getElementById('psMaskBtn');
  if (psMaskBtn) psMaskBtn.textContent = _shotBaseName(p.ref_mask) || '上传黑白遮罩 (可选)';
  document.getElementById('psMaskClr')?.classList.toggle('hidden', !state.swap.maskPath);
  renderSwapDrops();
  renderSwapExtraList();
  if (p.swap_engine != null || p.guide_video != null) {
    const eng = ['ref2va', 'viggle_swap', 'viggle_edit'].includes(p.swap_engine) ? p.swap_engine : 'ref2va';
    setSwapEngine(eng, { preserveCkpt: true, preserveMp: true, silent: true });
  }
  if (p.role_desc != null) syncSwapField('role', p.role_desc);
  if (p.target_desc != null) syncSwapField('target', p.target_desc);
  if (p.custom_prompt != null) syncSwapField('customPrompt', p.custom_prompt);
  syncSwapField('sceneNote', p.swap_scene_note || '');
  if (p.pins != null) syncSwapField('pins', p.pins);
  if (p.keyframe_until != null) syncSwapField('keyframeUntil', p.keyframe_until);
  if (p.size) {
    const pair = _parseSizePairJs(p.size, 2560);
    if (pair) { state.swap.customW = pair[0]; state.swap.customH = pair[1]; }
  }
  if (p.aspect) syncSwapField('aspect', p.aspect);
  if (p.mp) syncSwapField('mp', p.mp);
  if (p.duration_mode) syncSwapField('dur', p.duration_mode);
  if (p.start_sec != null) syncSwapField('start', p.start_sec);
  if (p.is_turnaround != null) syncSwapField('turn', !!p.is_turnaround);
  if (p.char_type) setSwapCharType(p.char_type);
  _sgSetIfOpt('pSwapStyle', p.prompt_style || 'concise', 'concise');
  if (p.keep_bg != null) document.getElementById('psKeepBg').checked = !!p.keep_bg;
  syncSwapField('blur', p.blur_mode || 'none');
  _sgSetIfOpt('psAudio', p.audio_mode || 'auto', 'auto');
  _sgSetIfOpt('psSpark', p.spark_mode || 'auto', 'auto');
  _sgSetIfOpt('psCkpt', p.checkpoint || 'auto', 'auto');
  _sgSetIfOpt('psTextEnc', p.text_encoder || '', '');
  _sgSetIfOpt('psDitQuant', p.dit_quant || 'auto', 'auto');
  _sgSetIfOpt('psAttnQuant', p.attn_quant || 'auto', 'auto');
  _sgSetIfOpt('psVaeDec', p.vae_dec_quant || 'int8', 'int8');
  _sgSetIfOpt('psRefCache', p.ref_cache || 'off', 'off');
  _sgSetIfOpt('psGuideMp', p.guide_mp || 'auto', 'auto');
  refreshCompatibilitySelects();
  if (p.lora != null) {
    const swLEl = document.getElementById('psLora');
    const swOkL = !swLEl || [...swLEl.options].some(o => o.value === p.lora);
    syncSwapField('lora', swOkL ? p.lora : 'auto');
  }
  if (p.lora_strength != null) syncSwapField('loraStr', p.lora_strength);
  state.swap.extraLoras = Array.isArray(p.extra_loras) ? p.extra_loras.map(x => ({ ...x })) : [];
  renderExtraLoras('swap');
  if (p.ref_tokens) document.getElementById('psRefTokens').value = p.ref_tokens;
  state.swap.refmods = _normalizeRefmodItems(p.refmods || []);
  renderRefmodLists('swap');
  if (p.window_mode) {
    document.getElementById('psWinMode').value = p.window_mode;
    document.getElementById('psWinManualRow').classList.toggle('hidden', p.window_mode !== 'manual');
  }
  if (p.window_frames) document.getElementById('psWinF').value = p.window_frames;
  if (p.window_overlap) document.getElementById('psWinO').value = p.window_overlap;
  _sgSetIfOpt('psWinBlend', p.window_blend || 'auto', 'auto');
  if (p.steps != null) document.getElementById('psSteps').value = p.steps;
  if (p.seed != null) document.getElementById('psSeed').value = p.seed;
  if (p.crf != null) document.getElementById('psCrf').value = p.crf;
  _sgSetIfOpt('psPixFmt', p.pix_fmt || 'yuv420p', 'yuv420p');
  _sgSetIfOpt('psCudaGraph', p.cuda_graph || 'auto', 'auto');
  _sgApplyChainedUpscaleParams('swap', p, true);
  _sgApplyLatentUpscaleParams('swap', 'ps', p);
  syncSparkReblockReuse('swap', p.spark_reblock_reuse || 'on');
  state.swap.dials = Array.isArray(p.dials) ? p.dials.map(x => ({ ...x })) : [];
  renderDialList('swap');
  syncControlField('swap', 'controlnet', p.controlnet || 'off');
  _sgApplyV0521Fields('ps', p);
  if (p.extra_args != null) document.getElementById('psExtra').value = p.extra_args;
  syncAllSearchSelects();
  invokeAction('schedulePreview', true);
}

/* ================= SWAP X-RAY / CURTAIN / PIP / FULLSCREEN STAGE ================= */

export async function toggleSwapPip() {
  if (document.pictureInPictureElement) {
    await document.exitPictureInPicture().catch(() => {});
    return;
  }
  const isXray = !document.getElementById('sw-xray-box')?.classList.contains('hidden');
  const vOrig = document.getElementById(isXray ? 'vidXrayOrig' : 'vidCurtOrig');
  const vOut = document.getElementById(isXray ? 'vidXrayOut' : 'vidCurtOut');
  if (!vOrig || !vOut || !vOut.src) return toast('请先加载对比视频');

  const probeCvs = document.createElement('canvas');
  const probeVid = document.createElement('video');
  if (typeof probeCvs.captureStream !== 'function' || typeof probeVid.requestPictureInPicture !== 'function') {
    return toast('当前浏览器不支持画中画小窗');
  }
  if (!_swapPipState) {
    probeVid.muted = true;
    probeVid.playsInline = true;
    probeVid.addEventListener('leavepictureinpicture', () => {
      if (_swapPipState) _swapPipState.active = false;
    });
    _swapPipState = { cvs: probeCvs, ctx: probeCvs.getContext('2d'), pipVid: probeVid, active: false };
  }
  const { cvs, ctx, pipVid } = _swapPipState;
  cvs.width = vOut.videoWidth || vOrig.videoWidth || 720;
  cvs.height = vOut.videoHeight || vOrig.videoHeight || 1280;
  _swapPipState.active = true;

  const drawLoop = () => {
    if (!_swapPipState || !_swapPipState.active) return;
    const modeXray = !document.getElementById('sw-xray-box')?.classList.contains('hidden');
    const vo = document.getElementById(modeXray ? 'vidXrayOrig' : 'vidCurtOrig');
    const vn = document.getElementById(modeXray ? 'vidXrayOut' : 'vidCurtOut');
    ctx.fillStyle = '#0F172A';
    ctx.fillRect(0, 0, cvs.width, cvs.height);
    if (modeXray) {
      const aOrig = Number(document.getElementById('xrayOrigRange')?.value ?? 100) / 100;
      const aOut = Number(document.getElementById('xrayOutRange')?.value ?? 50) / 100;
      if (vo && vo.readyState >= 2) { ctx.globalAlpha = aOrig; ctx.drawImage(vo, 0, 0, cvs.width, cvs.height); }
      if (vn && vn.readyState >= 2) { ctx.globalAlpha = aOut; ctx.drawImage(vn, 0, 0, cvs.width, cvs.height); }
      ctx.globalAlpha = 1;
    } else {
      if (vo && vo.readyState >= 2) ctx.drawImage(vo, 0, 0, cvs.width, cvs.height);
      const pct = parseFloat(document.getElementById('curtLine')?.style.left || '50') / 100;
      const sx = Math.round(cvs.width * pct);
      if (vn && vn.readyState >= 2 && sx < cvs.width) {
        ctx.save();
        ctx.beginPath();
        ctx.rect(sx, 0, cvs.width - sx, cvs.height);
        ctx.clip();
        ctx.drawImage(vn, 0, 0, cvs.width, cvs.height);
        ctx.restore();
      }
      ctx.fillStyle = '#FFFFFF';
      ctx.fillRect(sx - 1, 0, 2, cvs.height);
    }
    requestAnimationFrame(drawLoop);
  };
  drawLoop();
  if (!pipVid.srcObject) pipVid.srcObject = cvs.captureStream(30);
  await pipVid.play().catch(() => {});
  if (vOut.paused) vOut.play().catch(() => {});
  await pipVid.requestPictureInPicture().catch(err => {
    _swapPipState.active = false;
    toast('小窗打开失败：' + err.message);
  });
}

export function toggleSwapFullscreen() {
  const isXray = !document.getElementById('sw-xray-box')?.classList.contains('hidden');
  const target = isXray
    ? document.querySelector('#sw-xray-box .xray-box')
    : document.getElementById('sw-curt-box');
  if (!target) return;
  if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
  else if (target.requestFullscreen) target.requestFullscreen().catch(() => {});
}

export function initSwapSeekSync() {
  [['vidCurtOrig', 'vidCurtOut'], ['vidXrayOrig', 'vidXrayOut']].forEach(([origId, outId]) => {
    const vOrig = document.getElementById(origId);
    const vOut = document.getElementById(outId);
    if (!vOrig || !vOut || vOut._fullSyncBound) return;
    vOut._fullSyncBound = true;
    const syncTime = () => {
      if (Math.abs(vOrig.currentTime - vOut.currentTime) > 0.04) {
        try { vOrig.currentTime = vOut.currentTime; } catch {}
      }
    };
    vOut.addEventListener('play', () => { syncTime(); vOrig.play().catch(() => {}); });
    vOut.addEventListener('pause', () => { vOrig.pause(); syncTime(); });
    vOut.addEventListener('seeking', syncTime);
    vOut.addEventListener('seeked', syncTime);
    vOut.addEventListener('ratechange', () => { vOrig.playbackRate = vOut.playbackRate; });
  });
}

export function setSwapStage(m) {
  const prevMode = _activeSwapCompareMode();
  const prevIds = _swapPaneIds(prevMode);
  let curTime = 0, wasPlaying = false;
  for (const id of prevIds) {
    const v = document.getElementById(id);
    if (v && v.src) {
      if (v.currentTime > 0) curTime = v.currentTime;
      if (!v.paused && !v.ended) wasPlaying = true;
      break;
    }
  }
  pauseAllStageVideos();
  document.getElementById('swm-side')?.classList.toggle('active', m === 'side');
  document.getElementById('swm-curt')?.classList.toggle('active', m === 'curtain');
  document.getElementById('swm-xray')?.classList.toggle('active', m === 'xray');
  document.getElementById('sw-side-box')?.classList.toggle('hidden', m !== 'side');
  document.getElementById('sw-curt-box')?.classList.toggle('hidden', m !== 'curtain');
  document.getElementById('sw-xray-box')?.classList.toggle('hidden', m !== 'xray');
  if (m === 'xray') updateXrayOpacity();
  initSwapSeekSync();
  const nextIds = _swapPaneIds(m);
  const hasSwap = !!(activeStageItem && activeStageItem.kind === 'swap');
  ['vidSwapOut', 'vidSwapOrig', 'vidCurtOut', 'vidCurtOrig', 'vidXrayOut', 'vidXrayOrig'].forEach(id => {
    if (!nextIds.includes(id)) releaseVideoEl(document.getElementById(id));
  });
  nextIds.forEach((id, idx) => {
    const v = document.getElementById(id);
    if (!v) return;
    if (hasSwap) {
      const targetUrl = idx === 0 ? activeStageItem.url : (activeStageItem.orig_url || activeStageItem.url);
      if (targetUrl && v.getAttribute?.('src') !== targetUrl) v.src = targetUrl;
    }
    if (v.src) {
      const applyPos = () => {
        try { if (Number.isFinite(curTime)) v.currentTime = curTime; } catch {}
        if (wasPlaying) v.play?.().catch?.(() => {});
      };
      if (v.readyState >= 1 || curTime <= 0) applyPos();
      else if (typeof v.addEventListener === 'function') v.addEventListener('loadedmetadata', applyPos, { once: true });
    }
  });
}

export function updateXrayOpacity(triggerEl) {
  const root = (triggerEl && triggerEl.closest) ? triggerEl.closest('#sw-xray-box') : document.getElementById('sw-xray-box');
  if (!root) return;
  const origPct = Number(root.querySelector('#xrayOrigRange')?.value ?? 100);
  const outPct = Number(root.querySelector('#xrayOutRange')?.value ?? 50);
  const vOrig = root.querySelector('#vidXrayOrig');
  const vOut = root.querySelector('#vidXrayOut');
  if (vOrig) vOrig.style.opacity = String(origPct / 100);
  if (vOut) vOut.style.opacity = String(outPct / 100);
  ['#xrayOrigVal', '#xrayOrigCap'].forEach(sel => { const el = root.querySelector(sel); if (el) el.textContent = origPct + '%'; });
  ['#xrayOutVal', '#xrayOutCap'].forEach(sel => { const el = root.querySelector(sel); if (el) el.textContent = outPct + '%'; });
}

export function resetXrayOpacity(which, triggerEl) {
  const root = (triggerEl && triggerEl.closest) ? triggerEl.closest('#sw-xray-box') : document.getElementById('sw-xray-box');
  if (!root) return;
  const target = root.querySelector(which === 'orig' ? '#xrayOrigRange' : '#xrayOutRange');
  if (target) target.value = which === 'orig' ? '100' : '50';
  updateXrayOpacity(root);
}

export function dragCurt(e) {
  const boxEl = document.getElementById('sw-curt-box');
  if (!boxEl) return;
  const box = boxEl.getBoundingClientRect();
  if (!box || box.width <= 0) return;
  const cy = e.touches ? e.touches[0].clientY : e.clientY;
  // Ignore pointer/touch events on the native bottom video control bar
  if (Number.isFinite(cy) && (box.bottom - cy) < 54) return;
  const cx = e.touches ? e.touches[0].clientX : e.clientX;
  const p = Math.max(4, Math.min(96, ((cx - box.left) / box.width) * 100));
  document.getElementById('curtTop').style.clipPath = `inset(0 0 0 ${p}%)`;
  document.getElementById('curtLine').style.left = p + '%';
}

export function syncPlaySwap(play) {
  const isCurtain = !document.getElementById('sw-curt-box')?.classList.contains('hidden');
  const isXray = !document.getElementById('sw-xray-box')?.classList.contains('hidden');
  const activeIds = isXray ? ['vidXrayOrig', 'vidXrayOut'] : (isCurtain ? ['vidCurtOrig', 'vidCurtOut'] : ['vidSwapOrig', 'vidSwapOut']);
  ['vidSwapOrig', 'vidSwapOut', 'vidCurtOrig', 'vidCurtOut', 'vidXrayOrig', 'vidXrayOut']
    .filter(id => !activeIds.includes(id))
    .forEach(id => { const v = document.getElementById(id); if (v) { try { v.pause(); } catch {} } });
  activeIds.forEach(id => {
    const v = document.getElementById(id);
    if (v && v.src) { if (play) v.play().catch(() => {}); else v.pause(); }
  });
}

export function syncResetSwap() {
  ['vidSwapOrig', 'vidSwapOut', 'vidCurtOrig', 'vidCurtOut', 'vidXrayOrig', 'vidXrayOut'].forEach(id => {
    const v = document.getElementById(id);
    if (v) { try { v.pause(); v.currentTime = 0; } catch {} }
  });
}

export function applyUpscaleStageMode(it, modeOverride = '') {
  const imgUp = document.getElementById('imgUpOut');
  const vidUp = document.getElementById('vidUpOut');
  const cmpBox = document.getElementById('up-cmp-box');
  const has = !!(it && it.kind === 'upscale');
  const isVid = !!(has && !/\.(png|jpe?g|webp|bmp|gif)$/i.test(it.name || it.url || ''));
  const hasCmp = !!(has && it.source_url && cmpBox);
  if (!hasCmp) {
    cmpBox?.classList?.add('hidden');
    _UP_ALL_VIDS.forEach(id => releaseVideoEl(document.getElementById(id)));
    _UP_ALL_IMGS.forEach(id => {
      const el = document.getElementById(id);
      if (el) { try { el.removeAttribute?.('src'); if ('src' in el) el.src = ''; } catch {} }
    });
    if (!has) {
      imgUp?.classList?.add('hidden');
      vidUp?.classList?.add('hidden');
      releaseVideoEl(vidUp);
      if (imgUp) { try { imgUp.removeAttribute?.('src'); if ('src' in imgUp) imgUp.src = ''; } catch {} }
      return;
    }
    imgUp?.classList?.toggle('hidden', isVid);
    vidUp?.classList?.toggle('hidden', !isVid);
    if (isVid && vidUp) { vidUp.src = it.url; try { vidUp.pause(); } catch {} }
    else {
      releaseVideoEl(vidUp);
      if (imgUp) imgUp.src = it.url;
    }
    return;
  }
  imgUp?.classList?.add('hidden');
  vidUp?.classList?.add('hidden');
  releaseVideoEl(vidUp);
  if (imgUp) { try { imgUp.removeAttribute?.('src'); if ('src' in imgUp) imgUp.src = ''; } catch {} }

  cmpBox.classList.remove('hidden');
  const m = modeOverride || _activeUpscaleCompareMode();
  document.getElementById('upm-side')?.classList?.toggle('active', m === 'side');
  document.getElementById('upm-curt')?.classList?.toggle('active', m === 'curtain');
  document.getElementById('upm-xray')?.classList?.toggle('active', m === 'xray');
  document.getElementById('up-side-box')?.classList?.toggle('hidden', m !== 'side');
  document.getElementById('up-curt-box')?.classList?.toggle('hidden', m !== 'curtain');
  document.getElementById('up-xray-box')?.classList?.toggle('hidden', m !== 'xray');
  document.getElementById('upSyncVidBtns')?.classList?.toggle('hidden', !isVid);

  _UP_ALL_IMGS.forEach(id => document.getElementById(id)?.classList?.toggle('hidden', isVid));
  _UP_ALL_VIDS.forEach(id => document.getElementById(id)?.classList?.toggle('hidden', !isVid));

  const nextIds = _upscalePaneIds(m, isVid);
  _UP_ALL_VIDS.forEach(id => {
    if (!isVid || !nextIds.includes(id)) releaseVideoEl(document.getElementById(id));
  });
  _UP_ALL_IMGS.forEach(id => {
    if (isVid || !nextIds.includes(id)) {
      const el = document.getElementById(id);
      if (el) { try { el.removeAttribute?.('src'); if ('src' in el) el.src = ''; } catch {} }
    }
  });
  const [outId, origId] = nextIds;
  const outEl = document.getElementById(outId);
  const origEl = document.getElementById(origId);
  if (outEl) outEl.src = it.url;
  if (origEl) origEl.src = it.source_url;
  if (isVid) initUpscaleSeekSync();
  if (m === 'xray') updateUpXrayOpacity();
}

export function initUpscaleSeekSync() {
  [['vidUpCurtOrig', 'vidUpCurtOut'], ['vidUpXrayOrig', 'vidUpXrayOut']].forEach(([origId, outId]) => {
    const vOrig = document.getElementById(origId);
    const vOut = document.getElementById(outId);
    if (!vOrig || !vOut || vOut._fullSyncBound || typeof vOut.addEventListener !== 'function') return;
    vOut._fullSyncBound = true;
    const syncTime = () => {
      if (Math.abs((vOrig.currentTime || 0) - (vOut.currentTime || 0)) > 0.04) {
        try { vOrig.currentTime = vOut.currentTime; } catch {}
      }
    };
    vOut.addEventListener('play', () => { syncTime(); vOrig.play?.().catch?.(() => {}); });
    vOut.addEventListener('pause', () => { vOrig.pause?.(); syncTime(); });
    vOut.addEventListener('seeking', syncTime);
    vOut.addEventListener('seeked', syncTime);
    vOut.addEventListener('ratechange', () => { vOrig.playbackRate = vOut.playbackRate; });
  });
}

export function setUpscaleStage(m) {
  const it = activeStageItem && activeStageItem.kind === 'upscale' ? activeStageItem : null;
  const isVid = !!(it && !/\.(png|jpe?g|webp|bmp|gif)$/i.test(it.name || it.url || ''));
  const prevMode = _activeUpscaleCompareMode();
  let curTime = 0, wasPlaying = false;
  if (isVid) {
    for (const id of _upscalePaneIds(prevMode, true)) {
      const v = document.getElementById(id);
      if (v && v.src) {
        if (v.currentTime > 0) curTime = v.currentTime;
        if (!v.paused && !v.ended) wasPlaying = true;
        break;
      }
    }
  }
  pauseAllStageVideos();
  applyUpscaleStageMode(it, m);
  if (it && it.source_url && isVid) {
    _upscalePaneIds(m, true).forEach(id => {
      const v = document.getElementById(id);
      if (!v || !v.src) return;
      const applyPos = () => {
        try { if (Number.isFinite(curTime)) v.currentTime = curTime; } catch {}
        if (wasPlaying) v.play?.().catch?.(() => {});
      };
      if (v.readyState >= 1 || curTime <= 0) applyPos();
      else if (typeof v.addEventListener === 'function') v.addEventListener('loadedmetadata', applyPos, { once: true });
    });
  }
}

export function syncPlayUpscale(play) {
  const m = _activeUpscaleCompareMode();
  const activeIds = _upscalePaneIds(m, true);
  _UP_ALL_VIDS.filter(id => !activeIds.includes(id)).forEach(id => {
    const v = document.getElementById(id);
    if (v) { try { v.pause(); } catch {} }
  });
  activeIds.forEach(id => {
    const v = document.getElementById(id);
    if (v && v.src) { if (play) v.play?.().catch?.(() => {}); else v.pause?.(); }
  });
}

export function syncResetUpscale() {
  _UP_ALL_VIDS.forEach(id => {
    const v = document.getElementById(id);
    if (v) { try { v.pause?.(); v.currentTime = 0; } catch {} }
  });
}

export function dragUpCurt(e) {
  const boxEl = document.getElementById('up-curt-box');
  if (!boxEl || typeof boxEl.getBoundingClientRect !== 'function') return;
  const box = boxEl.getBoundingClientRect();
  if (!box || box.width <= 0) return;
  const isVid = !document.getElementById('vidUpCurtOut')?.classList?.contains('hidden');
  const cy = e.touches ? e.touches[0].clientY : e.clientY;
  if (isVid && Number.isFinite(cy) && (box.bottom - cy) < 54) return;
  const cx = e.touches ? e.touches[0].clientX : e.clientX;
  const p = Math.max(4, Math.min(96, ((cx - box.left) / box.width) * 100));
  const top = document.getElementById('upCurtTop');
  const line = document.getElementById('upCurtLine');
  if (top?.style) top.style.clipPath = `inset(0 0 0 ${p}%)`;
  if (line?.style) line.style.left = p + '%';
}

export function updateUpXrayOpacity(triggerEl) {
  const root = (triggerEl && triggerEl.closest) ? triggerEl.closest('#up-xray-box') : document.getElementById('up-xray-box');
  if (!root) return;
  const origPct = Number(root.querySelector('#upXrayOrigRange')?.value ?? 100);
  const outPct = Number(root.querySelector('#upXrayOutRange')?.value ?? 50);
  ['#imgUpXrayOrig', '#vidUpXrayOrig'].forEach(sel => {
    const el = root.querySelector(sel);
    if (el?.style) el.style.opacity = String(origPct / 100);
  });
  ['#imgUpXrayOut', '#vidUpXrayOut'].forEach(sel => {
    const el = root.querySelector(sel);
    if (el?.style) el.style.opacity = String(outPct / 100);
  });
  ['#upXrayOrigVal', '#upXrayOrigCap'].forEach(sel => { const el = root.querySelector(sel); if (el) el.textContent = origPct + '%'; });
  ['#upXrayOutVal', '#upXrayOutCap'].forEach(sel => { const el = root.querySelector(sel); if (el) el.textContent = outPct + '%'; });
}

export function resetUpXrayOpacity(which, triggerEl) {
  const root = (triggerEl && triggerEl.closest) ? triggerEl.closest('#up-xray-box') : document.getElementById('up-xray-box');
  if (!root) return;
  const target = root.querySelector(which === 'orig' ? '#upXrayOrigRange' : '#upXrayOutRange');
  if (target) target.value = which === 'orig' ? '100' : '50';
  updateUpXrayOpacity(root);
}

export function toggleUpscaleFullscreen() {
  const isXray = !document.getElementById('up-xray-box')?.classList?.contains('hidden');
  const target = isXray
    ? document.querySelector('#up-xray-box .xray-box')
    : document.getElementById('up-curt-box');
  if (!target) return;
  if (document.fullscreenElement) document.exitFullscreen?.().catch?.(() => {});
  else if (target.requestFullscreen) target.requestFullscreen().catch(() => {});
}

export async function openOutputFolder() {
  await callApiJson('/api/open-folder', { method: 'POST' }).catch(() => {});
}

registerActions({
  loadGallery, refreshGallerySafe, syncGalleryForCompletedTask, selectGalleryItem, syncGalleryActiveCard,
  toggleGalleryStarFilter, toggleGalleryStar, toggleStagePromptExpand, copyStagePrompt, renderStageParamsFold,
  pauseAllStageVideos, releaseStageVideos, clearActiveStage, renderActiveStage, handoffActiveToUpscale,
  selectGalleryByName, setGalPage, renderGallery, deleteGallery, extractLastFrameToVideo,
  handoffImage, reuseActiveStageMeta, applyMetaParamsToWorkspace, toggleSwapPip,
  toggleSwapFullscreen, initSwapSeekSync, setSwapStage, updateXrayOpacity,
  resetXrayOpacity, dragCurt, syncPlaySwap, syncResetSwap,
  applyUpscaleStageMode, setUpscaleStage, initUpscaleSeekSync, syncPlayUpscale, syncResetUpscale,
  dragUpCurt, updateUpXrayOpacity, resetUpXrayOpacity, toggleUpscaleFullscreen, openOutputFolder,
});
