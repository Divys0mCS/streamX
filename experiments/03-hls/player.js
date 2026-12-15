const video = document.querySelector("video");
const log = document.querySelector("ol");
const retry = document.querySelector("button");
const playlist = "/index.m3u8";
const mode = document.querySelector("#mode");
video.volume = 0.15;
retry.onclick = () => location.reload();

function record(message) {
  const item = document.createElement("li");
  item.textContent = message;
  log.append(item);
  if (log.children.length > 80) log.firstChild.remove();
  log.scrollTop = log.scrollHeight;
}

function fail(message) {
  if (!retry.hidden) return;
  document.querySelector("#error").textContent = message;
  retry.hidden = false;
  record("Playback error");
}

function update() {
  const duration = Number.isFinite(video.duration) ? video.duration.toFixed(1) : "—";
  document.querySelector("#time").textContent = video.currentTime.toFixed(1) + " / " + duration + " s";
  const ranges = video.buffered;
  const spans = Array.from({length: ranges.length}, (_, i) =>
    ranges.start(i).toFixed(1) + "–" + ranges.end(i).toFixed(1) + " s");
  document.querySelector("#buffer").textContent = "Buffered: " + (spans.join(", ") || "empty");
}

for (const event of ["loadedmetadata", "playing", "pause", "waiting", "seeking", "seeked", "ended", "volumechange"]) {
  video.addEventListener(event, () => { record(event); update(); });
}
video.ontimeupdate = video.onprogress = update;
video.onerror = () => fail("Media failed. Check the playlist, segments and codec support.");
update();

new PerformanceObserver(list => {
  for (const entry of list.getEntries()) {
    const path = new URL(entry.name).pathname;
    if (/\.(m3u8|ts)$/.test(path)) record(path + " · " + Math.round(entry.duration) + " ms");
  }
}).observe({entryTypes: ["resource"]});

function useLibrary() {
  if (!window.Hls || Hls.version !== "1.6.13" || !Hls.isSupported()) {
    fail("HLS.js 1.6.13 and Media Source Extensions are required.");
    return;
  }
  mode.textContent = "HLS.js " + Hls.version;
  const hls = new Hls();
  hls.on(Hls.Events.ERROR, (_, data) => {
    record(data.details);
    if (data.fatal) {
      fail("Stream failed: " + data.details + ". Check local media and reload.");
      hls.destroy();
    }
  });
  hls.attachMedia(video);
  hls.loadSource(playlist);
}

if (video.canPlayType("application/vnd.apple.mpegurl")) {
  mode.textContent = "Native HLS";
  video.src = playlist;
} else {
  const script = document.createElement("script");
  script.src = "/hls.min.js";
  script.onload = useLibrary;
  script.onerror = () => fail("Native HLS unavailable. Install the pinned local HLS.js dependency.");
  document.head.append(script);
}
