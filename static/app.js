const API = '/v1/audio/speech';
const STREAM_API = '/v1/audio/stream';

const textInput = document.getElementById('textInput');
const charCount = document.getElementById('charCount');
const voiceSelect = document.getElementById('voiceSelect');
const langSelect = document.getElementById('langSelect');
const speedSlider = document.getElementById('speedSlider');
const speedVal = document.getElementById('speedVal');
const stepsSlider = document.getElementById('stepsSlider');
const stepsVal = document.getElementById('stepsVal');
const formatSelect = document.getElementById('formatSelect');
const generateBtn = document.getElementById('generateBtn');
const output = document.getElementById('output');
const audioPlayer = document.getElementById('audioPlayer');
const downloadBtn = document.getElementById('downloadBtn');
const statsEl = document.getElementById('stats');
const statusEl = document.getElementById('status');
const historySection = document.getElementById('historySection');
const historyList = document.getElementById('historyList');
const clearHistoryBtn = document.getElementById('clearHistory');
const uploadVoiceBtn = document.getElementById('uploadVoiceBtn');
const voiceFileInput = document.getElementById('voiceFileInput');
const uploadStatus = document.getElementById('uploadStatus');
const streamToggle = document.getElementById('streamToggle');

let history = [];
let currentBlob = null;
let audioContext = null;
let isStreaming = false;

async function init() {
  await checkHealth();
  await loadVoices();
  setupListeners();
}

async function checkHealth() {
  try {
    const r = await fetch('/health');
    const d = await r.json();
    const dot = statusEl.querySelector('.dot');
    const textNode = statusEl.querySelector('.status-text');
    if (d.status === 'ok') {
      dot.className = 'dot connected';
      textNode.textContent = 'Online';
    } else {
      dot.className = 'dot disconnected';
      textNode.textContent = 'Offline';
    }
  } catch(e) {
    const dot = statusEl.querySelector('.dot');
    const textNode = statusEl.querySelector('.status-text');
    dot.className = 'dot disconnected';
    textNode.textContent = 'Offline';
  }
}

async function loadVoices() {
  try {
    const r = await fetch('/v1/audio/voices');
    const d = await r.json();
    voiceSelect.innerHTML = '';
    let lastType = '';
    d.voices.forEach(v => {
      if (v.type !== lastType) {
        const optgroup = document.createElement('optgroup');
        optgroup.label = v.type === 'openai_mapped' ? 'OpenAI' : v.type === 'native' ? 'Native' : 'Custom';
        voiceSelect.appendChild(optgroup);
        lastType = v.type;
      }
      const opt = document.createElement('option');
      opt.value = v.name;
      opt.textContent = v.type === 'openai_mapped' ? v.name + ' (' + v.supertonic_voice + ')' : v.name;
      voiceSelect.lastChild.appendChild(opt);
    });
    langSelect.innerHTML = '';
    d.languages.forEach(l => {
      const opt = document.createElement('option');
      opt.value = l.code;
      opt.textContent = l.name + ' (' + l.code + ')';
      langSelect.appendChild(opt);
    });
  } catch(e) { console.error('Failed to load voices', e); }
}

function setupListeners() {
  textInput.addEventListener('input', () => {
    const len = textInput.value.length;
    charCount.textContent = len;
    charCount.className = 'char-count';
    if (len > 4096) charCount.classList.add('danger');
    else if (len > 3500) charCount.classList.add('warn');
  });

  speedSlider.addEventListener('input', () => speedVal.textContent = speedSlider.value);
  stepsSlider.addEventListener('input', () => stepsVal.textContent = stepsSlider.value);
  generateBtn.addEventListener('click', generate);

  document.addEventListener('keydown', e => {
    if (e.ctrlKey && e.key === 'Enter') { e.preventDefault(); generate(); }
    if (e.key === 'Escape' && !audioPlayer.paused && !isStreaming) audioPlayer.pause();
  });

  clearHistoryBtn.addEventListener('click', () => {
    history = [];
    historyList.innerHTML = '';
    historySection.style.display = 'none';
  });

  uploadVoiceBtn.addEventListener('click', () => voiceFileInput.click());
  voiceFileInput.addEventListener('change', uploadVoice);
}

async function uploadVoice() {
  const file = voiceFileInput.files[0];
  if (!file) return;

  uploadStatus.textContent = 'Uploading...';
  uploadStatus.className = 'upload-status';

  try {
    const formData = new FormData();
    formData.append('file', file);

    const resp = await fetch('/v1/audio/voices/upload', {
      method: 'POST',
      body: formData,
    });

    if (!resp.ok) {
      const err = await resp.json().catch(() => ({}));
      throw new Error(err.detail || resp.statusText);
    }

    const result = await resp.json();
    uploadStatus.textContent = 'OK ' + result.message;
    uploadStatus.className = 'upload-status success';

    await loadVoices();
    voiceSelect.value = result.name;

  } catch(e) {
    uploadStatus.textContent = 'Error: ' + e.message;
    uploadStatus.className = 'upload-status error';
  } finally {
    voiceFileInput.value = '';
    setTimeout(() => { uploadStatus.textContent = ''; }, 5000);
  }
}

async function generate() {
  const text = textInput.value.trim();
  if (!text) return;

  let useStreaming = streamToggle.checked;
  const isLong = text.length > 200;
  if (isLong && !useStreaming) {
    streamToggle.checked = true;
    useStreaming = true;
  }

  generateBtn.disabled = true;
  generateBtn.textContent = useStreaming ? 'Streaming...' : 'Generating...';
  output.style.display = 'none';
  isStreaming = useStreaming;

  try {
    if (useStreaming) {
      await generateStreaming(text);
    } else {
      await generateNormal(text);
    }
  } catch(e) {
    alert('Error: ' + e.message);
  } finally {
    generateBtn.disabled = false;
    generateBtn.textContent = 'Generate';
    isStreaming = false;
  }
}

async function generateNormal(text) {
  const start = performance.now();
  const resp = await fetch(API, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      input: text,
      voice: voiceSelect.value,
      language: langSelect.value,
      speed: parseFloat(speedSlider.value),
      steps: parseInt(stepsSlider.value),
      response_format: formatSelect.value,
    }),
  });

  if (!resp.ok) {
    const err = await resp.json().catch(() => ({}));
    throw new Error(err.detail || resp.statusText);
  }

  const blob = await resp.blob();
  currentBlob = blob;
  const genTime = (performance.now() - start) / 1000;
  const audioDur = parseFloat(resp.headers.get('X-Audio-Duration') || '0');
  const rtf = parseFloat(resp.headers.get('X-RTF') || '0');
  const cps = audioDur > 0 ? text.length / genTime : 0;

  if (audioPlayer.src) URL.revokeObjectURL(audioPlayer.src);
  audioPlayer.src = URL.createObjectURL(blob);
  audioPlayer.style.display = 'block';
  streamInfo.style.display = 'none';
  downloadBtn.disabled = false;
  downloadBtn.textContent = 'Download';
  audioPlayer.play();

  statsEl.innerHTML =
    '<span>Gen: <strong>' + genTime.toFixed(2) + 's</strong></span>' +
    '<span>Dur: <strong>' + audioDur.toFixed(2) + 's</strong></span>' +
    '<span>RTF: <strong>' + rtf.toFixed(3) + '</strong></span>' +
    '<span>CPS: <strong>' + cps.toFixed(0) + '</strong></span>';

  downloadBtn.onclick = () => {
    const a = document.createElement('a');
    a.href = URL.createObjectURL(currentBlob);
    a.download = 'supersonic.' + formatSelect.value;
    a.click();
  };

  output.style.display = 'block';
  addToHistory(text, voiceSelect.value, langSelect.value, stepsSlider.value, audioDur);
}

async function generateStreaming(text) {
  const start = performance.now();

  if (!audioContext) {
    audioContext = new (window.AudioContext || window.webkitAudioContext)();
  }
  if (audioContext.state === 'suspended') {
    await audioContext.resume();
  }

  const bufferQueue = [];
  let totalDuration = 0;
  let chunksPlayed = 0;
  let currentSource = null;
  let keepReading = true;
  let streamDone = false;
  let streamSampleRate = 44100;

  const abortController = new AbortController();

  const response = await fetch(STREAM_API + '?chunk_size=300', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    signal: abortController.signal,
    body: JSON.stringify({
      input: text,
      voice: voiceSelect.value,
      language: langSelect.value,
      speed: parseFloat(speedSlider.value),
      steps: parseInt(stepsSlider.value),
      response_format: 'pcm',
    }),
  });

  if (!response.ok) {
    const err = await response.json().catch(() => ({}));
    throw new Error(err.detail || response.statusText);
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';

  while (keepReading) {
    const { done, value } = await reader.read();
    if (done) break;

    buffer += decoder.decode(value, { stream: true });
    const lines = buffer.split('\n');
    buffer = lines.pop();

    for (const line of lines) {
      if (!line.startsWith('data: ')) continue;
      const data = line.slice(6);
      try {
        const event = JSON.parse(data);

        if (event.type === 'metadata') {
          streamSampleRate = event.sample_rate || streamSampleRate;
          output.style.display = 'block';
          audioPlayer.style.display = 'none';
          streamInfo.style.display = 'block';
          downloadBtn.disabled = true;
          downloadBtn.textContent = 'Streaming';
          statsEl.innerHTML =
            '<span>Waiting</span>' +
            '<span>Chunks: <strong>' + event.total_chunks + '</strong></span>' +
            '<span>Rate: <strong>' + streamSampleRate + 'Hz</strong></span>';

        } else if (event.type === 'chunk') {
          const pcmData = atob(event.pcm_base64);
          const bytes = new Uint8Array(pcmData.length);
          for (let i = 0; i < pcmData.length; i++) bytes[i] = pcmData.charCodeAt(i);

          const int16 = new Int16Array(bytes.buffer);
          const float32 = new Float32Array(int16.length);
          for (let i = 0; i < int16.length; i++) float32[i] = int16[i] / 32768;

          const audioBuffer = audioContext.createBuffer(1, float32.length, streamSampleRate);
          audioBuffer.getChannelData(0).set(float32);

          bufferQueue.push(audioBuffer);
          totalDuration += event.duration;
          chunksPlayed++;

          // Update progress
          statsEl.innerHTML =
            '<span>Chunks: <strong>' + chunksPlayed + '</strong></span>' +
            '<span>Buffer: <strong>' + bufferQueue.length + '</strong></span>' +
            '<span>Dur: <strong>' + totalDuration.toFixed(1) + 's</strong></span>' +
            '<span>Progress: <strong>' + ((performance.now() - start) / 1000).toFixed(1) + 's</strong></span>';

          if (output.style.display !== 'block') {
            output.style.display = 'block';
            audioPlayer.style.display = 'none';
            streamInfo.style.display = 'block';
          }

          // Play chunk if not playing
          if (!currentSource) {
            playNextChunk();
          }

        } else if (event.type === 'done') {
          const genTime = (performance.now() - start) / 1000;
          statsEl.innerHTML =
            '<span>Done</span>' +
            '<span>Chunks: <strong>' + chunksPlayed + '</strong></span>' +
            '<span>Dur: <strong>' + totalDuration.toFixed(2) + 's</strong></span>' +
            '<span>Gen: <strong>' + genTime.toFixed(2) + 's</strong></span>';

          downloadBtn.disabled = false;
          downloadBtn.textContent = 'Streamed';

          addToHistory(text, voiceSelect.value, langSelect.value, stepsSlider.value, totalDuration);
          streamDone = true;
          break;

        } else if (event.type === 'error') {
          throw new Error(event.detail);
        }

      } catch(e) {
        console.error('Stream error:', e);
        throw e;
      }
    }
  }

  function playNextChunk() {
    if (bufferQueue.length === 0) {
      currentSource = null;
      if (streamDone) {
        downloadBtn.textContent = 'Streamed';
      }
      return;
    }

    currentSource = audioContext.createBufferSource();
    currentSource.buffer = bufferQueue.shift();
    currentSource.connect(audioContext.destination);
    currentSource.onended = () => {
      playNextChunk();
    };
    currentSource.start();
  }

  // Stop button behavior
  const stopHandler = () => {
    keepReading = false;
    abortController.abort();
    if (currentSource) {
      try { currentSource.stop(); } catch(e) {}
    }
  };

  // Clean up after stream ends
  setTimeout(() => {
    keepReading = false;
  }, 60000);
}

function addToHistory(text, voice, lang, steps, dur) {
  const item = { text, voice, lang, steps, dur, ts: new Date().toLocaleTimeString() };
  history.unshift(item);
  if (history.length > 20) history.pop();
  renderHistory();
}

function renderHistory() {
  if (history.length === 0) { historySection.style.display = 'none'; return; }
  historySection.style.display = 'block';
  historyList.innerHTML = history.map((h, i) =>
    '<div class="history-item" data-idx="' + i + '">' +
      '<div class="text"></div>' +
      '<div class="meta"><span></span><span></span><span></span><span></span><span></span></div>' +
    '</div>'
  ).join('');

  historyList.querySelectorAll('.history-item').forEach(el => {
    const h = history[el.dataset.idx];
    const textEl = el.querySelector('.text');
    const metaEls = el.querySelectorAll('.meta span');
    textEl.textContent = h.text.substring(0, 80) + (h.text.length > 80 ? '...' : '');
    metaEls[0].textContent = h.voice;
    metaEls[1].textContent = h.lang;
    metaEls[2].textContent = 'steps:' + h.steps;
    metaEls[3].textContent = h.dur.toFixed(1) + 's';
    metaEls[4].textContent = h.ts;
    el.addEventListener('click', () => {
      textInput.value = h.text;
      charCount.textContent = h.text.length;
      generate();
    });
  });
}

init();
