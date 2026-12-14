import { useEffect, useRef, useState } from 'react';
import { Modal } from 'react-native';
import {
  ActivityIndicator, Image, KeyboardAvoidingView, Linking, Platform, Pressable,
  ScrollView, StyleSheet, Text, TextInput, View,
} from 'react-native';
import { SafeAreaProvider, SafeAreaView } from 'react-native-safe-area-context';
import { File } from 'expo-file-system';
import { StatusBar } from 'expo-status-bar';
import * as ImagePicker from 'expo-image-picker';
import { useVideoPlayer, VideoView } from 'expo-video';

const DEFAULT_API = process.env.EXPO_PUBLIC_API_URL ?? '';

type Step = { title: string; instruction: string; video?: string; frame?: string };
type Mistake = { step: number; title: string; why: string; video?: string; failed?: boolean };
type Item = { name: string; price?: number; have_it?: boolean; why?: string; links?: { store: string; url: string }[] };
type Savings = { pro?: string; pro_cost?: number[]; diy_cost?: number[]; minutes?: number; saved?: number | null; items?: Item[]; tip?: string };
type Plan = {
  mode?: string; result?: string; mistake?: Mistake;
  object?: string; problem?: string; safe?: boolean; refusal_reason?: string | null;
  tools_needed?: string[]; steps: Step[]; savings?: Savings;
};
type Result = { videos: string[]; before: string; after: string; seconds?: number };
type Example = { title: string; job_id: string; thumb_rel: string; events: { kind: string; data: any }[] };
type Photo = { uri: string; mimeType?: string | null; width: number; height: number; link?: string };

const C = { bg: '#0E0F0C', card: '#1A1B17', line: '#2A2C25', text: '#F3F1EA', dim: '#9C9B92', accent: '#F2C14E', ok: '#4ED99B', warn: '#FF9B6A' };

function Clip({ uri }: { uri: string }) {
  const player = useVideoPlayer(uri, (p) => { p.loop = true; p.muted = true; p.play(); });
  return <VideoView player={player} style={s.video} contentFit="contain" nativeControls />;
}

const usd = (a?: number[]) => (!a ? '' : a[0] === a[1] ? `$${a[0]}` : `$${a[0]}–${a[1]}`);

function SavingsCard({ s: v }: { s: Savings }) {
  // Pro cost vs doing it yourself, and the cheapest things to buy, each with store search links.
  const pro = (v.pro_cost?.[1] ?? 0) > 0;
  return (
    <View style={[s.card, s.saveCard]}>
      <Text style={s.saveTitle}>{pro && v.saved ? `Skip the ${v.pro}: save about $${v.saved}` : 'The cheap way'}</Text>
      <Text style={s.body}>
        {pro ? `A ${v.pro} usually charges ${usd(v.pro_cost)}. ` : ''}Doing it yourself: {usd(v.diy_cost)}{v.minutes ? `, about ${v.minutes} min` : ''}.
      </Text>
      {(v.items ?? []).map((it, i) => (
        <View key={i} style={s.item}>
          <Text style={s.itemName}>{it.name} · {it.have_it || !it.price ? 'you probably have this' : `about $${it.price}`}</Text>
          {!!it.why && <Text style={s.itemWhy}>{it.why}</Text>}
          <View style={s.links}>
            {(it.links ?? []).map((l) => (
              <Pressable key={l.store} onPress={() => Linking.openURL(l.url)}><Text style={s.link}>{l.store}</Text></Pressable>
            ))}
          </View>
        </View>
      ))}
      {!!v.tip && <Text style={[s.body, { marginTop: 8 }]}>Tip: {v.tip}</Text>}
      <Text style={s.itemWhy}>Prices are estimates for big US stores. Check the store for today's price.</Text>
    </View>
  );
}

function LiveStage({ still, steps, done, status }: { still: string; steps: Step[]; done: boolean; status: string }) {
  // The fix happening on the user's own picture: every clip starts from this exact frame (or the
  // previous clip's last frame), so each step plays in place as soon as FastPAN2 finishes it.
  const clips = steps.map((st) => st.video).filter((v): v is string => !!v);
  const [i, setI] = useState(-1);          // clip playing; -1 = still photo
  const [waiting, setWaiting] = useState(false);
  const ref = useRef({ i: -1, clips, done, waiting: false });
  ref.current.clips = clips; ref.current.done = done;
  const player = useVideoPlayer(null, (p) => { p.muted = true; p.loop = false; });

  function go(n: number) {
    const r = ref.current;
    if (n === r.i) player.currentTime = 0; else player.replace(r.clips[n]);
    r.i = n; r.waiting = false; setI(n); setWaiting(false);
    player.play();
  }

  useEffect(() => {
    const sub = player.addListener('playToEnd', () => {
      const r = ref.current;
      if (r.clips[r.i + 1]) go(r.i + 1);
      else if (r.done) go(0);                       // all steps ready: loop the whole fix
      else { r.waiting = true; setWaiting(true); }  // hold the last frame until the next step lands
    });
    return () => sub.remove();
  }, [player]);

  useEffect(() => {
    const r = ref.current;
    if (r.i === -1 && clips[0]) go(0);
    else if (r.waiting && clips[r.i + 1]) go(r.i + 1);
    else if (r.waiting && done) go(0);
  }, [clips.length, done]);

  const total = steps.length;
  const holdFrame = i >= 0 ? steps[i]?.frame : undefined;
  const label = i < 0 ? (status || 'Starting...')
    : waiting ? `Rendering step ${i + 2} of ${total}...`
    : `Step ${i + 1} of ${total}: ${steps[i]?.title ?? ''}`;
  return (
    <View style={s.stage}>
      <Image source={{ uri: waiting && holdFrame ? holdFrame : still }} style={StyleSheet.absoluteFill} resizeMode="cover" />
      {i >= 0 && !waiting && <VideoView player={player} style={StyleSheet.absoluteFill} contentFit="cover" nativeControls={false} />}
      <View style={s.chip}>
        {done ? <Text style={[s.chipDot, { color: C.ok }]}>●</Text> : i >= 0 && !waiting ? <Text style={s.chipDot}>●</Text> : <ActivityIndicator size="small" color={C.accent} />}
        <Text style={s.chipText} numberOfLines={1}>{done ? `Fixed. ${label}` : label}</Text>
      </View>
      {total > 0 && (
        <View style={s.segments}>
          {steps.map((st, k) => (
            <View key={k} style={[s.segment, { backgroundColor: k === i ? C.accent : st.video ? C.ok : 'rgba(255,255,255,0.3)' }]} />
          ))}
        </View>
      )}
    </View>
  );
}

function MistakeCard({ m }: { m: Mistake }) {
  // The wrong way, simulated by FastPAN2 from the same frame as the right way.
  return (
    <View style={s.mistake}>
      <Text style={[s.stepNum, { color: C.warn }]}>DON'T DO THIS</Text>
      <Text style={s.stepTitle}>{m.title}</Text>
      <Text style={s.body}>{m.why}</Text>
      {m.video ? <Clip uri={m.video} /> : (
        <View style={[s.video, s.empty]}><ActivityIndicator color={C.warn} /><Text style={s.emptyText}>Simulating the wrong way</Text></View>
      )}
    </View>
  );
}

function Playlist({ uris }: { uris: string[] }) {
  // Plays the whole fix: one stitched video, or the step clips back to back.
  const idx = useRef(0);
  const player = useVideoPlayer(uris[0], (p) => { p.muted = true; p.loop = uris.length === 1; p.play(); });
  useEffect(() => {
    if (uris.length < 2) return;
    const sub = player.addListener('playToEnd', () => {
      idx.current = (idx.current + 1) % uris.length;
      player.replace(uris[idx.current]);
      player.play();
    });
    return () => sub.remove();
  }, [player, uris]);
  return <VideoView player={player} style={s.video} contentFit="contain" nativeControls />;
}

export default function App() {
  const [api, setApi] = useState(DEFAULT_API);
  const [showSettings, setShowSettings] = useState(!DEFAULT_API);
  const [photo, setPhoto] = useState<Photo | null>(null);
  const [problem, setProblem] = useState('');
  const [link, setLink] = useState('');
  const [status, setStatus] = useState('');
  const [plan, setPlan] = useState<Plan | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [elapsed, setElapsed] = useState<number | null>(null);
  const [result, setResult] = useState<Result | null>(null);
  const [showResult, setShowResult] = useState(false);
  const [still, setStill] = useState<string | null>(null);  // the exact frame FastPAN2 starts from
  const [done, setDone] = useState(false);
  const [examples, setExamples] = useState<Example[]>([]);
  const pollRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => () => { if (pollRef.current) clearTimeout(pollRef.current); }, []);

  const base = api.replace(/\/+$/, '');

  useEffect(() => {  // ready-made fixes for everyday struggles; the row stays hidden if the server has none
    if (!base) return;
    fetch(`${base}/api/examples`).then((r) => r.json()).then((j) => setExamples(j.examples ?? [])).catch(() => setExamples([]));
  }, [base]);

  async function pick(fromCamera: boolean) {
    setError('');
    if (fromCamera) {  // the photo library picker needs no permission on iOS
      const perm = await ImagePicker.requestCameraPermissionsAsync();
      if (!perm.granted) { setError('Camera permission is needed to take a photo.'); return; }
    }
    // 'compatible' makes iOS hand over JPEG instead of HEIC, which the server can read
    const opts: ImagePicker.ImagePickerOptions = {
      mediaTypes: ['images'], quality: 0.8,
      preferredAssetRepresentationMode: ImagePicker.UIImagePickerPreferredAssetRepresentationMode.Compatible,
    };
    const res = fromCamera ? await ImagePicker.launchCameraAsync(opts) : await ImagePicker.launchImageLibraryAsync(opts);
    if (res.canceled) return;
    const a = res.assets[0];
    setPhoto({ uri: a.uri, mimeType: a.mimeType, width: a.width, height: a.height });
    setPlan(null); setStatus(''); setElapsed(null); setResult(null); setStill(null); setDone(false);
  }

  function applyLink() {
    // A pasted image link (Google Images, a direct image or a data: URL); the server downloads it.
    const url = link.trim();
    if (!/^(https?:|data:image\/)/i.test(url)) { setError('Paste a link that starts with http, https or data:image.'); return; }
    setError(''); setPhoto({ uri: url, width: 0, height: 0, link: url });
    setPlan(null); setStatus(''); setElapsed(null); setResult(null); setStill(null); setDone(false);
  }

  async function start() {
    if (!photo) return;
    if (!base) { setShowSettings(true); setError('Set the server URL first.'); return; }
    setBusy(true); setError(''); setPlan(null); setElapsed(null); setResult(null); setStill(null); setDone(false);
    setStatus('Looking at your photo...');
    try {
      // Expo's fetch takes a Blob, not React Native's { uri, name, type } object.
      // expo-file-system's File is a Blob that reads from the picked photo's uri.
      const form = new FormData();
      if (photo.link) form.append('photo_url', photo.link);
      else form.append('photo', new File(photo.uri));
      form.append('problem', problem);
      const r = await fetch(`${base}/api/jobs`, { method: 'POST', body: form });
      if (!r.ok) {
        const msg = await r.json().then((j) => j.error).catch(() => null);
        setBusy(false); setStatus(''); setError(msg ?? `Server said ${r.status}`); return;
      }
      const { job_id } = await r.json();
      poll(job_id, 0, null);
    } catch (e: any) {
      setBusy(false); setStatus(''); setError(`Could not reach the server. ${e?.message ?? ''}`);
    }
  }

  function handle(events: { kind: string; data: any }[], current: Plan | null) {
    // Applies job events to the screen; used by live jobs and by saved examples.
    let p = current;
    let finished = false;
    for (const ev of events) {
      const d = ev.data;
      if (ev.kind === 'received' && d.start_rel) {
        setStill(`${base}/media/${d.start_rel}`);
      } else if (ev.kind === 'plan') {
        p = { ...d, steps: d.steps ?? [] };
        if (d.safe === false) { finished = true; setStatus(''); }
        else setStatus(`Making step 1 of ${p!.steps.length}...`);
      } else if (ev.kind === 'step_started') {
        setStatus(`Making step ${d.index} of ${d.total}...`);
      } else if (ev.kind === 'clip' && p) {
        p = { ...p, steps: p.steps.map((st, i) => (i === d.index - 1 ? { ...st, video: `${base}/media/${d.rel}`, frame: d.frame_rel && `${base}/media/${d.frame_rel}` } : st)) };
      } else if (ev.kind === 'savings' && p) {
        p = { ...p, savings: d };
      } else if (ev.kind === 'mistake' && p?.mistake) {
        p = { ...p, mistake: { ...p.mistake, video: `${base}/media/${d.rel}` } };
      } else if (ev.kind === 'mistake_error' && p?.mistake) {
        p = { ...p, mistake: { ...p.mistake, failed: true } };
      } else if (ev.kind === 'done') {
        finished = true; setDone(true); setStatus('Fixed. All steps ready.'); setElapsed(d.seconds);
        const vids = d.full_rel ? [d.full_rel] : (d.clip_rels ?? []);
        setResult({ videos: vids.map((r: string) => `${base}/media/${r}`), before: `${base}/media/${d.before_rel}`,
                    after: `${base}/media/${d.after_rel}`, seconds: d.seconds });
      } else if (ev.kind === 'error') {
        finished = true; setStatus(''); setError(d.message);
      }
    }
    return { p, finished };
  }

  function poll(jobId: string, seen: number, current: Plan | null) {
    pollRef.current = setTimeout(async () => {
      try {
        const { events } = await (await fetch(`${base}/api/jobs/${jobId}`)).json();
        const { p, finished } = handle(events.slice(seen), current);
        setPlan(p);
        if (finished) setBusy(false);
        else poll(jobId, events.length, p);
      } catch {
        poll(jobId, seen, current); // network blip: keep trying
      }
    }, 2000);
  }

  function playExample(x: Example) {
    if (pollRef.current) clearTimeout(pollRef.current);
    setPhoto({ uri: `${base}/media/${x.thumb_rel}`, width: 1248, height: 704 });
    setBusy(false); setError(''); setResult(null); setDone(false); setElapsed(null); setStill(null);
    const { p } = handle(x.events, null);
    setPlan(p); setStatus(`Example: ${x.title}`);
  }

  function reset() {
    if (pollRef.current) clearTimeout(pollRef.current);
    setPhoto(null); setLink(''); setPlan(null); setProblem(''); setStatus(''); setBusy(false); setError(''); setElapsed(null);
    setResult(null); setShowResult(false); setStill(null); setDone(false);
  }

  const portrait = photo ? photo.height > photo.width : false;

  return (
    <SafeAreaProvider>
    <SafeAreaView style={s.root}>
      <StatusBar style="light" />
      <KeyboardAvoidingView style={{ flex: 1 }} behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
        <ScrollView contentContainerStyle={s.scroll} keyboardShouldPersistTaps="handled">
          <Pressable onLongPress={() => setShowSettings((v) => !v)}>
            <Text style={s.powered}>POWERED BY PAN 2 WORLD MODEL</Text>
            <Text style={s.brand}>Fix It All</Text>
          </Pressable>
          <Text style={s.tagline}>Send a photo. See the fix, step by step, on your own thing.</Text>

          {showSettings && (
            <View style={s.card}>
              <Text style={s.label}>Server URL</Text>
              <TextInput value={api} onChangeText={setApi} placeholder="https://xxxx.trycloudflare.com"
                placeholderTextColor={C.dim} autoCapitalize="none" autoCorrect={false} style={s.input} />
            </View>
          )}

          {photo && (busy || plan) && plan?.safe !== false && (
            <LiveStage still={still ?? photo.uri} steps={plan?.steps ?? []} done={done} status={status} />
          )}

          {!plan && !busy && (
            <>
              {photo ? (
                <View>
                  {photo.link ? (
                    <View style={[s.photo, s.empty]}>
                      <Text style={s.emptyText}>Image link added. The server downloads it when you tap Fix it.</Text>
                      <Image source={{ uri: photo.uri }} style={[StyleSheet.absoluteFill, { borderRadius: 14 }]} resizeMode="cover" />
                    </View>
                  ) : <Image source={{ uri: photo.uri }} style={s.photo} resizeMode="cover" />}
                  {portrait && <Text style={s.hint}>Tip: landscape photos work best. All of this one is kept, with blurred sides.</Text>}
                  {!!photo.link && <Text style={s.hint} numberOfLines={1}>Using the pasted link</Text>}
                </View>
              ) : (
                <View style={[s.photo, s.empty]}><Text style={s.emptyText}>Take a landscape photo of the thing that's broken</Text></View>
              )}

              <View style={s.row}>
                <Pressable style={[s.btn, s.btnGhost]} onPress={() => pick(true)} disabled={busy}><Text style={s.btnGhostText}>Camera</Text></Pressable>
                <Pressable style={[s.btn, s.btnGhost]} onPress={() => pick(false)} disabled={busy}><Text style={s.btnGhostText}>Photos</Text></Pressable>
              </View>

              <View style={s.row}>
                <TextInput value={link} onChangeText={setLink} editable={!busy} placeholder="or paste an image link"
                  placeholderTextColor={C.dim} autoCapitalize="none" autoCorrect={false} keyboardType="url"
                  style={[s.input, { flex: 1 }]} />
                <Pressable style={[s.btn, s.btnGhost, { flex: 0, paddingHorizontal: 18 }, !link.trim() && { opacity: 0.4 }]}
                  onPress={applyLink} disabled={busy || !link.trim()}><Text style={s.btnGhostText}>Use</Text></Pressable>
              </View>

              <TextInput value={problem} onChangeText={setProblem} editable={!busy}
                placeholder={"Say what to do and how, or just: fix it\ne.g. take the trap off, clean it, put it back"}
                placeholderTextColor={C.dim} multiline
                style={[s.input, { marginTop: 12, minHeight: 84, textAlignVertical: 'top' }]} />

              <Pressable style={[s.btn, s.btnMain, (!photo || busy) && { opacity: 0.4 }]} onPress={start} disabled={!photo || busy}>
                {busy ? <ActivityIndicator color={C.bg} /> : <Text style={s.btnMainText}>Fix it</Text>}
              </Pressable>

              {examples.length > 0 && (
                <>
                  <Text style={[s.label, { marginTop: 22 }]}>Or watch a fix people struggle with</Text>
                  <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: 10 }}>
                    {examples.map((x) => (
                      <Pressable key={x.job_id} style={s.exCard} onPress={() => playExample(x)}>
                        <Image source={{ uri: `${base}/media/${x.thumb_rel}` }} style={s.exThumb} />
                        <Text style={s.exTitle} numberOfLines={2}>{x.title}</Text>
                      </Pressable>
                    ))}
                  </ScrollView>
                </>
              )}
            </>
          )}

          {!!status && (
            <View style={s.statusRow}>
              {busy && <ActivityIndicator color={C.accent} />}
              <Text style={s.status}>{status}{elapsed ? `  (${elapsed}s)` : ''}</Text>
            </View>
          )}
          {!!error && <Text style={s.error}>{error}</Text>}

          {plan && plan.safe === false && (
            <View style={[s.card, { borderColor: C.warn }]}>
              <Text style={[s.stepTitle, { color: C.warn }]}>Better call a pro</Text>
              <Text style={s.body}>{plan.refusal_reason}</Text>
            </View>
          )}

          {plan && plan.safe !== false && (
            <>
              <View style={s.card}>
                <Text style={s.badge}>{plan.mode === 'user_steps' ? 'FOLLOWING YOUR STEPS' : plan.mode === 'quick' ? 'QUICK FIX' : 'AUTO FIX'}</Text>
                <Text style={s.object}>{plan.object}</Text>
                <Text style={s.body}>{plan.problem}</Text>
                {!!plan.tools_needed?.length && <Text style={s.tools}>You'll need: {plan.tools_needed.join(', ')}</Text>}
              </View>
              {plan.savings && <SavingsCard s={plan.savings} />}
              {plan.steps.map((st, i) => (
                <View key={i} style={s.card}>
                  <Text style={s.stepNum}>STEP {i + 1} OF {plan.steps.length}</Text>
                  <Text style={s.stepTitle}>{st.title}</Text>
                  <Text style={s.body}>{st.instruction}</Text>
                  {st.video ? <Clip uri={st.video} /> : (
                    <View style={[s.video, s.empty]}><ActivityIndicator color={C.dim} /><Text style={s.emptyText}>Making this step's video</Text></View>
                  )}
                  {plan.mistake && plan.mistake.step === i + 1 && !plan.mistake.failed && <MistakeCard m={plan.mistake} />}
                </View>
              ))}
              <Text style={s.disclaimer}>Videos are illustrations. Follow the written steps, and stop if anything looks unsafe.</Text>
            </>
          )}

          {result && !showResult && (
            <Pressable style={[s.btn, s.btnMain]} onPress={() => setShowResult(true)}><Text style={s.btnMainText}>Open the fix</Text></Pressable>
          )}

          {(plan || error) && !busy && (
            <Pressable style={[s.btn, s.btnGhost, { marginTop: 8 }]} onPress={reset}><Text style={s.btnGhostText}>Fix something else</Text></Pressable>
          )}
        </ScrollView>
      </KeyboardAvoidingView>

      <Modal visible={showResult && !!result} animationType="slide" presentationStyle="pageSheet" onRequestClose={() => setShowResult(false)}>
        {result && (
          <ScrollView style={{ backgroundColor: C.bg }} contentContainerStyle={s.scroll}>
            <Text style={[s.brand, { color: C.ok }]}>Fixed.</Text>
            {!!plan?.result && <Text style={s.tagline}>{plan.result}</Text>}
            <Playlist uris={result.videos} />
            {plan?.mistake?.video && <MistakeCard m={plan.mistake} />}
            <View style={[s.row, { marginTop: 14 }]}>
              <View style={{ flex: 1 }}><Text style={s.label}>Before</Text><Image source={{ uri: result.before }} style={s.thumb} /></View>
              <View style={{ flex: 1 }}><Text style={[s.label, { color: C.ok }]}>After</Text><Image source={{ uri: result.after }} style={s.thumb} /></View>
            </View>
            {!!result.seconds && <Text style={s.disclaimer}>Made in {result.seconds}s with FastPAN2. Videos are illustrations; follow the written steps.</Text>}
            <Pressable style={[s.btn, s.btnGhost, { marginTop: 14 }]} onPress={() => setShowResult(false)}><Text style={s.btnGhostText}>See the steps</Text></Pressable>
            <Pressable style={[s.btn, s.btnMain]} onPress={reset}><Text style={s.btnMainText}>Fix something else</Text></Pressable>
          </ScrollView>
        )}
      </Modal>
    </SafeAreaView>
    </SafeAreaProvider>
  );
}

const s = StyleSheet.create({
  root: { flex: 1, backgroundColor: C.bg },
  scroll: { padding: 20, paddingBottom: 60 },
  powered: { alignSelf: 'flex-start', backgroundColor: '#7DD3FC', color: '#04223A', fontSize: 14, fontWeight: '900', letterSpacing: 1.5,
             paddingHorizontal: 12, paddingVertical: 6, borderRadius: 999, overflow: 'hidden', marginTop: 8, marginBottom: 6 },
  brand: { color: C.accent, fontSize: 34, fontWeight: '800', letterSpacing: -0.5, marginTop: 8 },
  tagline: { color: C.dim, fontSize: 15, marginTop: 4, marginBottom: 18 },
  card: { backgroundColor: C.card, borderColor: C.line, borderWidth: 1, borderRadius: 14, padding: 14, marginTop: 12 },
  label: { color: C.dim, fontSize: 12, marginBottom: 6, textTransform: 'uppercase', letterSpacing: 1 },
  input: { backgroundColor: C.card, borderColor: C.line, borderWidth: 1, borderRadius: 10, color: C.text, padding: 12, fontSize: 16 },
  photo: { width: '100%', aspectRatio: 16 / 9, borderRadius: 14, backgroundColor: C.card },
  empty: { alignItems: 'center', justifyContent: 'center', borderWidth: 1, borderColor: C.line, borderStyle: 'dashed', gap: 8 },
  emptyText: { color: C.dim, fontSize: 14, textAlign: 'center', paddingHorizontal: 24 },
  hint: { color: C.accent, fontSize: 13, marginTop: 6 },
  row: { flexDirection: 'row', gap: 10, marginTop: 12 },
  btn: { flex: 1, borderRadius: 12, paddingVertical: 14, alignItems: 'center', justifyContent: 'center' },
  btnGhost: { borderWidth: 1, borderColor: C.line, backgroundColor: C.card },
  btnGhostText: { color: C.text, fontWeight: '600', fontSize: 16 },
  btnMain: { backgroundColor: C.accent, marginTop: 14, flex: 0 },
  btnMainText: { color: C.bg, fontWeight: '800', fontSize: 17 },
  statusRow: { flexDirection: 'row', alignItems: 'center', gap: 10, marginTop: 16 },
  status: { color: C.text, fontSize: 15 },
  error: { color: C.warn, marginTop: 12, fontSize: 14 },
  object: { color: C.text, fontSize: 20, fontWeight: '700' },
  saveCard: { borderColor: C.ok },
  saveTitle: { color: C.ok, fontSize: 18, fontWeight: '700', marginBottom: 6 },
  item: { marginTop: 10 },
  itemName: { color: C.text, fontSize: 15, fontWeight: '600' },
  itemWhy: { color: C.dim, fontSize: 13, marginTop: 2 },
  links: { flexDirection: 'row', gap: 16, marginTop: 4 },
  link: { color: C.accent, fontSize: 14, fontWeight: '600' },
  tools: { color: C.ok, marginTop: 8, fontSize: 14 },
  stepNum: { color: C.accent, fontSize: 12, fontWeight: '700', letterSpacing: 1 },
  stepTitle: { color: C.text, fontSize: 18, fontWeight: '700', marginTop: 4 },
  body: { color: C.dim, fontSize: 15, marginTop: 4, lineHeight: 21 },
  exCard: { width: 150, backgroundColor: C.card, borderColor: C.line, borderWidth: 1, borderRadius: 12, overflow: 'hidden' },
  exThumb: { width: '100%', aspectRatio: 1248 / 704, backgroundColor: '#000' },
  exTitle: { color: C.text, fontSize: 13, fontWeight: '600', padding: 8 },
  stage: { width: '100%', aspectRatio: 1248 / 704, borderRadius: 14, overflow: 'hidden', backgroundColor: '#000' },
  chip: { position: 'absolute', top: 10, left: 10, right: 10, flexDirection: 'row', alignItems: 'center', gap: 6, alignSelf: 'flex-start' },
  chipDot: { color: '#FF4D4D', fontSize: 12 },
  chipText: { color: '#fff', fontSize: 13, fontWeight: '700', backgroundColor: 'rgba(0,0,0,0.55)', paddingHorizontal: 8, paddingVertical: 4, borderRadius: 8, overflow: 'hidden', flexShrink: 1 },
  segments: { position: 'absolute', left: 10, right: 10, bottom: 10, flexDirection: 'row', gap: 4 },
  segment: { flex: 1, height: 4, borderRadius: 2 },
  video: { width: '100%', aspectRatio: 1248 / 704, borderRadius: 10, marginTop: 10, backgroundColor: '#000' },
  badge: { color: C.bg, backgroundColor: C.accent, alignSelf: 'flex-start', fontSize: 11, fontWeight: '800', letterSpacing: 1, paddingHorizontal: 8, paddingVertical: 3, borderRadius: 6, marginBottom: 8, overflow: 'hidden' },
  thumb: { width: '100%', aspectRatio: 1248 / 704, borderRadius: 10, backgroundColor: '#000' },
  mistake: { borderColor: C.warn, borderWidth: 1, borderRadius: 12, padding: 12, marginTop: 12, backgroundColor: '#2A1A14' },
  disclaimer: { color: C.dim, fontSize: 12, marginTop: 14, textAlign: 'center' },
});
