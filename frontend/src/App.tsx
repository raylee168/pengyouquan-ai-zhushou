import { ChangeEvent, useEffect, useMemo, useState } from 'react';
import {
  Check,
  ChevronRight,
  Copy,
  Download,
  ImagePlus,
  Loader2,
  RefreshCw,
  Sparkles,
  Trash2,
  Wallet
} from 'lucide-react';
import { api, formatTokens } from './api/client';
import type { Album, AnalysisResult, Plan, PlanId, Task, TokenTransaction, UploadedPhoto, UserProfile } from './types';

type View = 'generate' | 'albums' | 'wallet';

const sceneFallback = {
  spring_outing: '春游',
  kid_daily: '晒娃',
  travel: '旅行',
  birthday: '生日',
  kindergarten: '幼儿园',
  daily: '日常',
  festival: '节日'
};

const moodFallback = {
  happy: '开心',
  healing: '治愈',
  relaxed: '松弛',
  proud: '骄傲',
  tired_but_ok: '有点累',
  gentle: '温柔',
  funny: '搞笑'
};

const styleFallback = {
  daily: '日常口语',
  cultural: '有点文化',
  funny: '搞笑段子',
  low_energy: '轻微丧感',
  rednote: '小红书感',
  elegant: '高级简短'
};

export function App() {
  const [view, setView] = useState<View>('generate');
  const [user, setUser] = useState<UserProfile | null>(null);
  const [plans, setPlans] = useState<Plan[]>([]);
  const [taskId, setTaskId] = useState('');
  const [photos, setPhotos] = useState<UploadedPhoto[]>([]);
  const [analysis, setAnalysis] = useState<AnalysisResult | null>(null);
  const [scene, setScene] = useState('spring_outing');
  const [mood, setMood] = useState('happy');
  const [copyStyle, setCopyStyle] = useState('daily');
  const [location, setLocation] = useState('添加地点');
  const [copyText, setCopyText] = useState('');
  const [selectedPlan, setSelectedPlan] = useState<PlanId>('hd');
  const [task, setTask] = useState<Task | null>(null);
  const [resultAlbums, setResultAlbums] = useState<Album[]>([]);
  const [albums, setAlbums] = useState<Album[]>([]);
  const [transactions, setTransactions] = useState<TokenTransaction[]>([]);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');

  useEffect(() => {
    refreshAll();
  }, []);

  const selectedPlanInfo = useMemo(() => plans.find((plan) => plan.id === selectedPlan), [plans, selectedPlan]);
  const canGenerate = Boolean(taskId && analysis && copyText && selectedPlanInfo && !busy);

  async function refreshAll() {
    const [profile, planList, albumList, txList] = await Promise.all([
      api.profile(),
      api.plans(),
      api.albums(),
      api.transactions()
    ]);
    setUser(profile.user);
    setPlans(planList.plans);
    setAlbums(albumList.albums);
    setTransactions(txList.transactions);
  }

  async function handleFiles(event: ChangeEvent<HTMLInputElement>) {
    const files = Array.from(event.target.files || []);
    event.target.value = '';
    if (files.length < 6) {
      setMessage('至少上传 6 张照片。');
      return;
    }
    if (files.length > 12) {
      setMessage('最多上传 12 张照片，请删减后再试。');
      return;
    }
    setBusy(true);
    setMessage('正在上传照片...');
    setAnalysis(null);
    setResultAlbums([]);
    setTask(null);
    try {
      const uploaded = await api.upload(files);
      setTaskId(uploaded.task_id);
      setPhotos(uploaded.photos);
      setMessage('正在识别照片内容...');
      const analyzed = await api.analyze(uploaded.task_id);
      applyAnalysis(analyzed);
      setMessage('AI 已帮你选好，可直接生成。');
    } catch (error) {
      setMessage(error instanceof Error ? error.message : '上传失败');
    } finally {
      setBusy(false);
    }
  }

  function applyAnalysis(next: AnalysisResult) {
    setAnalysis(next);
    setPhotos(next.photos);
    setScene(next.scene);
    setMood(next.mood);
    setCopyStyle(next.copy_style);
    setLocation(next.location);
    setCopyText(next.copy_text);
  }

  async function rewrite(style: string) {
    if (!taskId) return;
    setBusy(true);
    setMessage('正在换一句文案...');
    try {
      const next = await api.rewriteCopy(taskId, { rewrite_style: style, location });
      setCopyStyle(next.style);
      setCopyText(next.copy_text);
      setMessage('文案已更新。');
    } catch (error) {
      setMessage(error instanceof Error ? error.message : '文案更新失败');
    } finally {
      setBusy(false);
    }
  }

  async function generate() {
    if (!canGenerate || !analysis) return;
    setBusy(true);
    setMessage('已确认生成，正在扣除 Token...');
    try {
      await api.generate(taskId, {
        plan: selectedPlan,
        scene,
        mood,
        copy_style: copyStyle,
        location,
        copy_text: copyText,
        template_id: analysis.template_id
      });
      setMessage('正在合成相册...');
      await pollTask(taskId);
      await refreshAll();
      setMessage('生成成功，已保存到我的相册。');
    } catch (error) {
      setMessage(error instanceof Error ? error.message : '生成失败');
    } finally {
      setBusy(false);
    }
  }

  async function pollTask(id: string) {
    for (let index = 0; index < 40; index += 1) {
      const response = await api.task(id);
      setTask(response.task);
      setResultAlbums(response.albums);
      if (response.task.status === 'success') return;
      if (response.task.status === 'failed' || response.task.status === 'refunded') {
        throw new Error(response.task.error_message || '生成失败，Token 已按规则处理');
      }
      await new Promise((resolve) => window.setTimeout(resolve, 700));
    }
    throw new Error('生成时间较长，请稍后到我的相册查看');
  }

  async function copyToClipboard(text: string) {
    await navigator.clipboard.writeText(text);
    setMessage('文案已复制。');
  }

  async function upgrade(albumId: string) {
    setBusy(true);
    try {
      await api.upgradeAlbum(albumId);
      await refreshAll();
      setMessage('已升级高清版。');
    } catch (error) {
      setMessage(error instanceof Error ? error.message : '升级失败');
    } finally {
      setBusy(false);
    }
  }

  async function removeAlbum(albumId: string) {
    setBusy(true);
    try {
      await api.deleteAlbum(albumId);
      await refreshAll();
      setMessage('作品已删除。');
    } catch (error) {
      setMessage(error instanceof Error ? error.message : '删除失败');
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="app">
      <header className="topbar">
        <button className="brand" onClick={() => setView('generate')}>
          <Sparkles size={22} />
          <span>春日相册 AI</span>
        </button>
        <nav>
          <button className={view === 'generate' ? 'active' : ''} onClick={() => setView('generate')}>
            生成
          </button>
          <button className={view === 'albums' ? 'active' : ''} onClick={() => setView('albums')}>
            我的相册
          </button>
          <button className={view === 'wallet' ? 'active' : ''} onClick={() => setView('wallet')}>
            Token 钱包
          </button>
        </nav>
        <div className="balance">
          <Wallet size={18} />
          {user ? formatTokens(user.token_balance) : '--'} Token
        </div>
      </header>

      {message && <div className="toast">{message}</div>}

      {view === 'generate' && (
        <section className="workspace">
          <aside className="steps">
            <Step done={photos.length > 0} label="上传照片" />
            <Step done={Boolean(analysis)} label="AI 选好" />
            <Step done={Boolean(selectedPlanInfo)} label="选择档位" />
            <Step done={task?.status === 'success'} label="保存相册" />
          </aside>

          <section className="mainflow">
            <UploadPanel photos={photos} busy={busy} onFiles={handleFiles} />
            {analysis && (
              <AiChoicePanel
                analysis={analysis}
                scene={scene}
                mood={mood}
                copyStyle={copyStyle}
                location={location}
                copyText={copyText}
                onScene={setScene}
                onMood={setMood}
                onStyle={(style) => {
                  setCopyStyle(style);
                  rewrite(style);
                }}
                onLocation={setLocation}
                onCopy={setCopyText}
                onRewrite={rewrite}
              />
            )}
            {(task?.status === 'processing' || resultAlbums.length > 0) && (
              <ResultPanel
                task={task}
                albums={resultAlbums}
                copyText={copyText}
                onCopy={() => copyToClipboard(copyText)}
              />
            )}
          </section>

          <aside className="sidepanel">
            <PlanSelector
              plans={plans}
              selectedPlan={selectedPlan}
              balance={user?.token_balance || 0}
              onSelect={setSelectedPlan}
            />
            <button className="primary wide" disabled={!canGenerate} onClick={generate}>
              {busy ? <Loader2 className="spin" size={18} /> : <Check size={18} />}
              确认生成并扣除 {selectedPlanInfo ? formatTokens(selectedPlanInfo.tokens) : '--'} Token
            </button>
            <CostBreakdown />
          </aside>
        </section>
      )}

      {view === 'albums' && (
        <AlbumList
          albums={albums}
          onCopy={copyToClipboard}
          onUpgrade={upgrade}
          onDelete={removeAlbum}
          onRegenerate={(album) => {
            setCopyText(album.copy_text);
            setView('generate');
            setMessage('已带回文案，可上传照片再生成一版。');
          }}
        />
      )}

      {view === 'wallet' && <WalletPanel user={user} transactions={transactions} />}
    </main>
  );
}

function Step({ done, label }: { done: boolean; label: string }) {
  return (
    <div className={`step ${done ? 'done' : ''}`}>
      <span>{done ? <Check size={16} /> : <ChevronRight size={16} />}</span>
      {label}
    </div>
  );
}

function UploadPanel({
  photos,
  busy,
  onFiles
}: {
  photos: UploadedPhoto[];
  busy: boolean;
  onFiles: (event: ChangeEvent<HTMLInputElement>) => void;
}) {
  return (
    <section className="panel upload">
      <div className="section-title">
        <div>
          <p>第一步</p>
          <h1>上传照片，一键生成朋友圈</h1>
        </div>
        <label className="upload-button">
          <ImagePlus size={18} />
          选择照片
          <input type="file" accept="image/jpeg,image/png,image/webp" multiple onChange={onFiles} disabled={busy} />
        </label>
      </div>
      {photos.length === 0 ? (
        <div className="empty-preview">
          <div className="mock-poster">
            {Array.from({ length: 9 }).map((_, index) => (
              <span key={index} />
            ))}
          </div>
          <p>支持 6 到 12 张照片，推荐 9 张。系统会自动选主图、写文案、排版相册。</p>
        </div>
      ) : (
        <div className="photo-grid">
          {photos.map((photo) => (
            <img key={photo.photo_id} src={photo.thumbnail_url} alt="已上传照片" />
          ))}
        </div>
      )}
    </section>
  );
}

function AiChoicePanel({
  analysis,
  scene,
  mood,
  copyStyle,
  location,
  copyText,
  onScene,
  onMood,
  onStyle,
  onLocation,
  onCopy,
  onRewrite
}: {
  analysis: AnalysisResult;
  scene: string;
  mood: string;
  copyStyle: string;
  location: string;
  copyText: string;
  onScene: (value: string) => void;
  onMood: (value: string) => void;
  onStyle: (value: string) => void;
  onLocation: (value: string) => void;
  onCopy: (value: string) => void;
  onRewrite: (style: string) => void;
}) {
  const scenes = analysis.labels?.scenes || sceneFallback;
  const moods = analysis.labels?.moods || moodFallback;
  const styles = analysis.labels?.copy_styles || styleFallback;
  return (
    <section className="panel choices">
      <div className="section-title compact">
        <div>
          <p>AI 已帮你选好</p>
          <h2>不想改就直接下一步</h2>
        </div>
      </div>
      <ChipGroup label="场景" items={scenes} value={scene} aiValue={analysis.scene} onChange={onScene} />
      <ChipGroup label="心情" items={moods} value={mood} aiValue={analysis.mood} onChange={onMood} />
      <ChipGroup label="文案风格" items={styles} value={copyStyle} aiValue={analysis.copy_style} onChange={onStyle} />
      <label className="field">
        <span>地点</span>
        <input value={location} onChange={(event) => onLocation(event.target.value)} />
      </label>
      <label className="field copy-field">
        <span>朋友圈文案</span>
        <textarea value={copyText} onChange={(event) => onCopy(event.target.value)} />
      </label>
      <div className="rewrite-row">
        <button onClick={() => onRewrite('daily')}>换一句</button>
        <button onClick={() => onRewrite('funny')}>更搞笑</button>
        <button onClick={() => onRewrite('cultural')}>更有文化</button>
        <button onClick={() => onRewrite('elegant')}>更高级</button>
      </div>
    </section>
  );
}

function ChipGroup({
  label,
  items,
  value,
  aiValue,
  onChange
}: {
  label: string;
  items: Record<string, string>;
  value: string;
  aiValue: string;
  onChange: (value: string) => void;
}) {
  return (
    <div className="chip-group">
      <strong>{label}</strong>
      <div>
        {Object.entries(items).map(([key, name]) => (
          <button key={key} className={value === key ? 'selected' : ''} onClick={() => onChange(key)}>
            {name}
            {key === aiValue && <small>AI</small>}
          </button>
        ))}
      </div>
    </div>
  );
}

function PlanSelector({
  plans,
  selectedPlan,
  balance,
  onSelect
}: {
  plans: Plan[];
  selectedPlan: PlanId;
  balance: number;
  onSelect: (value: PlanId) => void;
}) {
  return (
    <section className="panel plans">
      <p className="kicker">生成档位</p>
      <h2>余额 {formatTokens(balance)} Token</h2>
      <div className="plan-list">
        {plans.map((plan) => (
          <button key={plan.id} className={selectedPlan === plan.id ? 'selected' : ''} onClick={() => onSelect(plan.id)}>
            <span>
              {plan.name}
              {plan.recommended && <em>推荐</em>}
            </span>
            <strong>{formatTokens(plan.tokens)}</strong>
            <small>{plan.description}</small>
          </button>
        ))}
      </div>
    </section>
  );
}

function CostBreakdown() {
  return (
    <section className="panel cost">
      <p className="kicker">成本说明</p>
      <ul>
        <li>
          <span>图片处理</span>
          <strong>约 20%</strong>
        </li>
        <li>
          <span>AI 文案与选图</span>
          <strong>约 15%</strong>
        </li>
        <li>
          <span>相册合成</span>
          <strong>约 35%</strong>
        </li>
        <li>
          <span>存储与重试</span>
          <strong>约 30%</strong>
        </li>
      </ul>
      <p>确认生成后立即扣除 Token，作品会保存到我的相册，后续下载不再扣费。</p>
    </section>
  );
}

function ResultPanel({
  task,
  albums,
  copyText,
  onCopy
}: {
  task: Task | null;
  albums: Album[];
  copyText: string;
  onCopy: () => void;
}) {
  if (!task || task.status === 'processing') {
    return (
      <section className="panel progress">
        <div className="section-title compact">
          <div>
            <p>生成中</p>
            <h2>正在保存到我的相册</h2>
          </div>
          <Loader2 className="spin" />
        </div>
        <progress max="100" value={task?.progress || 35} />
        <div className="progress-steps">
          <span>分析照片</span>
          <span>生成文案</span>
          <span>合成相册</span>
          <span>保存作品</span>
        </div>
      </section>
    );
  }
  return (
    <section className="panel result">
      <div className="section-title compact">
        <div>
          <p>生成完成</p>
          <h2>已保存到我的相册</h2>
        </div>
        <button onClick={onCopy}>
          <Copy size={16} />
          复制文案
        </button>
      </div>
      <p className="copy-preview">{copyText}</p>
      <div className="result-grid">
        {albums.map((album) => (
          <a key={album.album_id} href={album.image_url} download>
            <img src={album.thumbnail_url} alt={album.title} />
            <span>
              <Download size={15} />
              保存图片
            </span>
          </a>
        ))}
      </div>
    </section>
  );
}

function AlbumList({
  albums,
  onCopy,
  onUpgrade,
  onDelete,
  onRegenerate
}: {
  albums: Album[];
  onCopy: (text: string) => void;
  onUpgrade: (albumId: string) => void;
  onDelete: (albumId: string) => void;
  onRegenerate: (album: Album) => void;
}) {
  return (
    <section className="page-section">
      <div className="page-heading">
        <p>我的相册</p>
        <h1>生成过的作品都在这里</h1>
      </div>
      {albums.length === 0 ? (
        <div className="empty-state">还没有作品。上传照片生成后，会自动保存在这里。</div>
      ) : (
        <div className="album-grid">
          {albums.map((album) => (
            <article className="album-item" key={album.album_id}>
              <img src={album.thumbnail_url} alt={album.title} />
              <div>
                <h2>{album.title}</h2>
                <p>{album.copy_text}</p>
                <small>
                  {album.plan === 'watermark' ? '水印版' : album.plan === 'hd' ? '高清版' : '3 张创意版'} ·{' '}
                  {formatTokens(album.tokens_consumed)} Token
                </small>
                <div className="album-actions">
                  <a href={album.image_url} download>
                    <Download size={15} />
                    下载
                  </a>
                  <button onClick={() => onCopy(album.copy_text)}>
                    <Copy size={15} />
                    文案
                  </button>
                  <button onClick={() => onRegenerate(album)}>
                    <RefreshCw size={15} />
                    再生成
                  </button>
                  {album.has_watermark && <button onClick={() => onUpgrade(album.album_id)}>升级高清</button>}
                  <button className="danger" onClick={() => onDelete(album.album_id)} aria-label="删除作品">
                    <Trash2 size={15} />
                  </button>
                </div>
              </div>
            </article>
          ))}
        </div>
      )}
    </section>
  );
}

function WalletPanel({ user, transactions }: { user: UserProfile | null; transactions: TokenTransaction[] }) {
  return (
    <section className="page-section wallet-page">
      <div className="page-heading">
        <p>Token 钱包</p>
        <h1>{user ? formatTokens(user.token_balance) : '--'} Token</h1>
      </div>
      <div className="wallet-strip">
        <span>赠送 Token：{user ? formatTokens(user.gift_token_balance) : '--'}</span>
        <span>付费 Token：{user ? formatTokens(user.paid_token_balance) : '--'}</span>
        <span>¥10 = 1,000,000 Token</span>
      </div>
      <div className="tx-list">
        {transactions.map((tx) => (
          <div key={tx.id} className="tx-row">
            <span>{tx.description}</span>
            <strong className={tx.amount < 0 ? 'minus' : 'plus'}>
              {tx.amount > 0 ? '+' : ''}
              {formatTokens(tx.amount)}
            </strong>
            <small>余额 {formatTokens(tx.balance_after)}</small>
          </div>
        ))}
      </div>
    </section>
  );
}
