// Draws a reel at any moment: seek(seconds). The preview calls it while the sound plays, and the export once for
// every frame. What it draws depends on the moment alone, never on what was drawn before.

const query = new URLSearchParams(location.search);
const post = query.get("format") === "post";
// The cover is a still picture of a reel: the first review with its stars, and without a reply that is still to come.
const cover = query.get("format") === "cover";
const HEIGHT = post ? 1350 : 1920;
const stage = document.getElementById("stage");
const AVATARS = ["#00695c", "#ef6c00", "#5d4037", "#ad1457", "#4527a0", "#1565c0", "#558b2f"];
const STAR = "M12 17.27 18.18 21l-1.64-7.03L22 9.24l-7.19-.61L12 2 9.19 8.63 2 9.24l5.46 4.73L5.82 21z";

function el(tag, className, ...children) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  node.append(...children);
  return node;
}

const clamp = (value, low = 0, high = 1) => Math.min(high, Math.max(low, value));
const smooth = (x) => x * x * (3 - 2 * x);
const pop = (x) => 1 + 2.2 * (x - 1) ** 3 + 1.2 * (x - 1) ** 2; // goes a little too far, then settles
// How far something has come that begins at `start`: from 0 to 1.
const step = (time, start, length) => clamp((time - start) / length);

const isWord = (text) => /[\p{L}\p{N}]/u.test(text);

// ---- Building

function star() {
  const shape = (name) => {
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
    svg.setAttribute("viewBox", "0 0 24 24");
    svg.setAttribute("class", name);
    path.setAttribute("d", STAR);
    svg.append(path);
    return svg;
  };
  return el("div", "star", shape("empty"), shape("full"));
}

// Text with every word in a span, to find out where it stands. What isn't said, such as emoji, is a mark.
function spans(text) {
  return text.split(/(\s+)/).map((piece) => (piece.trim() ? el("span", isWord(piece) ? "word" : "mark", piece) : piece));
}

function buildCard(scene) {
  const name = scene.author ?? "Anonymous";
  const avatar = el("div", "avatar", scene.author ? [...scene.author][0].toUpperCase() : "?");
  const sum = [...name].reduce((total, letter) => total + letter.codePointAt(0), 0);
  avatar.style.background = scene.author ? AVATARS[sum % AVATARS.length] : "#80868b";
  const who = el("div", "who", avatar, el("div", "", el("div", "name", name), ...(scene.place ? [el("div", "place", scene.place)] : [])));
  const head = el("div", "head", who);
  if (scene.stars !== null || scene.age) {
    const stars = scene.stars === null ? [] : [el("div", "stars", ...Array.from({ length: 5 }, star))];
    head.append(el("div", "rating", ...stars, ...(scene.age ? [el("span", "", scene.age)] : [])));
  }
  const flow = el("div", "flow");
  let text = null;
  let reply = null;
  let replyText = null;
  if (scene.text.trim()) {
    text = el("p", "text", ...spans(scene.text));
    text.lang = scene.language;
    flow.append(text);
  }
  if (scene.reply) {
    replyText = el("p", "", ...spans(scene.reply));
    replyText.lang = scene.reply_language;
    reply = el("div", "reply", el("div", "", el("h2", "", "Response from the owner"), replyText));
    flow.append(reply);
  }
  const view = el("div", "view", flow);
  return { box: el("div", "card", head, view), head, view, flow, text, reply, replyText };
}

function chunks(words, letters) {
  const found = [];
  let chunk = [];
  let length = 0;
  for (const word of words) {
    if (chunk.length && length + word.text.length > letters) {
      found.push(chunk);
      chunk = [];
      length = 0;
    }
    chunk.push(word);
    length += word.text.length + 1;
    if (/[.!?…]$/.test(word.text) && length > letters / 3) {
      found.push(chunk);
      chunk = [];
      length = 0;
    }
  }
  if (chunk.length) found.push(chunk);
  return found;
}

// Subtitles have no timings of their own, so they are spread over the line by their length.
function subtitleWords(line) {
  const words = line.subtitle.split(/\s+/).filter(Boolean);
  const letters = words.reduce((sum, word) => sum + word.length + 1, 0);
  let at = line.start;
  return words.map((text) => {
    const word = { text, start: at };
    at += ((line.end - line.start) * (text.length + 1)) / letters;
    return word;
  });
}

// ---- Measuring

function area(look) {
  if (post) return { top: 60, height: HEIGHT - 120 };
  // Profiles show only the middle of a cover, at 3:4.
  if (cover) return { top: 280, height: 1360 };
  // Instagram puts its own buttons and texts over the top and the bottom of a reel.
  return look.captions || look.subtitles ? { top: 200, height: 980 } : { top: 230, height: 1250 };
}

// The largest letters with which everything fits. If even the smallest don't, the text scrolls.
function fit(card, room) {
  const [largest, smallest] = post ? [78, 26] : [82, 58];
  const padding = parseFloat(getComputedStyle(card.box).paddingTop) * 2;
  const most = room - padding - card.head.offsetHeight;
  for (let size = largest; size >= smallest; size -= 2) {
    card.flow.style.setProperty("--size", `${size}px`);
    if (card.flow.offsetHeight <= most) break;
  }
  return most;
}

// When each line of a text should be in view, going by the words that are spoken.
function stops(node, spoken, flow) {
  const shown = [...node.querySelectorAll(".word")];
  const words = spoken.filter((word) => isWord(word.text));
  if (!shown.length) return [];
  const top = flow.getBoundingClientRect().top;
  const scale = flow.getBoundingClientRect().height / flow.offsetHeight;
  const found = [];
  words.forEach((word, index) => {
    const span = shown[Math.min(shown.length - 1, Math.floor((index * shown.length) / words.length))];
    const y = (span.getBoundingClientRect().top - top) / scale;
    if (!found.length || y > found.at(-1).y + 1) found.push({ time: word.start, y });
  });
  return found;
}

// When each word of a text appears if that is when it is spoken, and how much taller each new line makes the text.
function appearing(node, spoken) {
  const words = spoken.filter((word) => isWord(word.text));
  const count = node.querySelectorAll(".word").length;
  if (!words.length || !count) return null;
  const pieces = [...node.querySelectorAll("span")];
  const scale = node.getBoundingClientRect().height / node.offsetHeight;
  const lines = [];
  let number = 0;
  let time = words[0].start;
  const shown = pieces.map((piece) => {
    if (piece.className === "word") time = words[Math.floor((number++ * words.length) / count)].start;
    const y = piece.getBoundingClientRect().top / scale;
    if (!lines.length || y > lines.at(-1).y + 10) lines.push({ y, time, more: lines.length ? y - lines.at(-1).y : 0 });
    return { piece, time };
  });
  return { node, shown, lines, full: node.offsetHeight, least: node.offsetHeight - (lines.at(-1).y - lines[0].y) };
}

function prepare(scene, look, index, count) {
  const { top, height } = area(look);
  const node = el("div", "scene");
  stage.append(node);
  const line = (speaker) => scene.lines.find((one) => one.speaker === speaker);
  const reviewer = line("reviewer");
  const owner = line("owner");
  const made = { scene, node, top, height, first: index === 0, last: index === count - 1, owner };

  if (look.original) {
    made.image = el("img");
    made.image.src = `/api/projects/${query.get("project")}/screenshots/${scene.screenshot}`;
    made.box = el("div", "shot", made.image);
    node.append(made.box);
  } else {
    Object.assign(made, buildCard(scene));
    node.append(made.box);
  }
  made.measure = () => {
    const spoken = scene.lines.filter((one) => one.speaker !== "narrator");
    made.from = spoken[0]?.start ?? scene.start;
    made.to = spoken.at(-1)?.end ?? scene.end;
    if (look.original) {
      if (post && made.image.offsetHeight > height) made.box.style.width = `${(960 * height) / made.image.offsetHeight}px`;
      if (post) made.box.style.left = `${(1080 - made.box.offsetWidth) / 2}px`;
      made.full = made.image.offsetHeight;
      return;
    }
    made.most = fit(made, height);
    made.around = made.box.offsetHeight - made.view.offsetHeight;
    made.textHeight = made.text?.offsetHeight ?? 0;
    made.replyHeight = made.reply?.offsetHeight ?? 0;
    // A narrator comes first, and the text waits for the reviewer.
    made.textAt = line("narrator") && reviewer ? reviewer.start - 0.4 : null;
    made.ownerAt = owner ? owner.start - 0.4 : made.to;
    made.replyAt = look.reply_at_once ? made.textAt : made.ownerAt;
    if (cover) {
      made.textAt = null;
      made.replyAt = look.reply_at_once ? null : Infinity;
      made.ownerAt = Infinity;
      made.stops = [];
      return;
    }
    if (look.as_read && !post) {
      made.appearing = [
        made.text && reviewer ? appearing(made.text, reviewer.words) : null,
        made.reply && owner && !look.reply_at_once ? appearing(made.replyText, owner.words) : null,
      ];
    }
    made.stops = [
      ...(reviewer && made.text ? stops(made.text, reviewer.words, made.flow) : []),
      ...(owner && made.reply ? stops(made.reply, owner.words, made.flow) : []),
    ];
  };

  if (!post && !cover && (look.captions || look.subtitles)) {
    made.band = el("div", "band");
    node.append(made.band);
    made.captions = look.captions ? scene.lines.map((one) => ({ line: one, chunks: chunks(one.words, 22) })) : [];
    made.subtitles = look.subtitles
      ? scene.lines.filter((one) => one.subtitle).map((one) => ({ line: one, chunks: chunks(subtitleWords(one), 60) }))
      : [];
  }
  return made;
}

// ---- Drawing

const round = (value) => Math.round(value * 100) / 100;

function scrolled(made, time, content, view) {
  let y = 0;
  for (const stop of made.stops) {
    const target = Math.max(0, stop.y - view * 0.4);
    y += (target - y) * smooth(step(time, stop.time - 0.3, 0.6));
  }
  return clamp(y, 0, Math.max(0, content - view));
}

function drawBand(made, time, state) {
  const parts = [];
  const find = (sets) => {
    const set = sets.find(({ line }) => time >= line.start - 0.05 && time < line.end + 0.15);
    return set?.chunks.findLast((chunk) => chunk[0].start <= time + 0.05) ?? null;
  };
  const caption = find(made.captions);
  if (caption) {
    const now = caption.findLast((word) => word.start <= time + 0.05);
    parts.push(el("div", "caption", ...caption.flatMap((word) => [el("span", word === now ? "now" : "", word.text), " "])));
    state.push(caption[0].start, now?.start);
  }
  const subtitle = find(made.subtitles);
  if (subtitle) {
    parts.push(el("div", "subtitle", subtitle.map((word) => word.text).join(" ")));
    state.push("s", subtitle[0].start);
  }
  made.band.replaceChildren(...parts);
}

// Shows the words that have been spoken, and returns how much of the height is still missing.
function appear(text, time, state) {
  if (!text) return 0;
  const height = text.lines.reduce((sum, line) => sum + line.more * smooth(step(time, line.time - 0.3, 0.3)), text.least);
  let seen = 0;
  for (const { piece, time: at } of text.shown) {
    const visible = round(step(time, at - 0.08, 0.12));
    piece.style.opacity = visible;
    seen += visible;
  }
  text.node.style.height = `${round(height)}px`;
  state.push(round(seen), round(height));
  return text.full - height;
}

function drawScene(made, time) {
  const { scene, box, top, height } = made;
  const state = [scene.start];
  let boxHeight;
  if (made.image) {
    boxHeight = Math.min(made.full, height);
    box.style.height = `${boxHeight}px`;
    const y = cover ? 0 : round((made.full - boxHeight) * smooth(step(time, made.from + 1, Math.max(1, made.to - made.from - 2))));
    made.image.style.transform = `translateY(${-y}px)`;
    state.push(y);
  } else {
    const text = made.textAt === null ? 1 : smooth(step(time, made.textAt, 0.4));
    const reply = made.replyAt === null ? 1 : smooth(step(time, made.replyAt, 0.45));
    const answering = smooth(step(time, made.ownerAt, 0.45));
    const [unread, unanswered] = (made.appearing ?? []).map((one) => appear(one, time, state));
    const content = (made.textHeight - (unread ?? 0)) * text + (made.replyHeight - (unanswered ?? 0)) * reply;
    const view = Math.min(content, made.most);
    const y = round(scrolled(made, time, content, view));
    boxHeight = made.around + view;
    made.view.style.height = `${view}px`;
    made.flow.style.transform = `translateY(${-y}px)`;
    // Text that goes on above or below fades out there.
    const above = clamp(y / 40) * 70;
    const below = clamp((content - view - y) / 40) * 70;
    made.view.style.maskImage = `linear-gradient(transparent, #000 ${round(above)}px, #000 calc(100% - ${round(below)}px), transparent)`;
    if (made.text) made.text.style.opacity = text * (made.owner && !post ? 1 - 0.45 * answering : 1);
    if (made.reply) made.reply.style.opacity = reply;
    made.box.querySelectorAll(".star").forEach((star, index) => {
      const full = index < (scene.stars ?? 0) ? step(time, scene.start + 0.3 + index * 0.11, 0.3) : 0;
      star.lastChild.style.opacity = full > 0 ? 1 : 0;
      star.lastChild.style.transform = `scale(${round(pop(full))})`;
      state.push(round(full));
    });
    state.push(round(text), round(reply), round(answering), round(view), round(content), y);
  }
  // The very first picture is what Instagram shows as the cover, so there the card is visible from the start.
  const come = step(time, scene.start, 0.5);
  const leave = made.last ? 0 : smooth(step(time, scene.end - 0.35, 0.35));
  const move = (made.first ? 0 : (1 - pop(come)) * 500) - leave * 700;
  box.style.top = `${top + (height - boxHeight) / 2}px`;
  box.style.transform = `translateY(${round(move)}px) scale(${round((0.94 + 0.06 * pop(come)) * 1000) / 1000})`;
  box.style.opacity = made.first ? 1 - leave : Math.min(come * 3, 1 - leave);
  state.push(round(come), round(leave));
  if (made.band) drawBand(made, time, state);
  return state;
}

// ---- Start

function scale() {
  stage.style.transform = `scale(${document.documentElement.clientWidth / 1080})`;
}

try {
  const response = await fetch(`/api/projects/${query.get("project")}/reels/${query.get("reel")}`);
  const reel = await response.json();
  if (!response.ok) throw new Error(reel.detail);
  const { look } = reel;
  stage.style.height = `${HEIGHT}px`;
  stage.className = `${look.background} ${look.dark ? "dark" : ""}`;
  const still = post || cover;
  const chosen = still ? [reel.scenes[Number(query.get("scene") ?? 0)]] : reel.scenes;
  const scenes = chosen.map((scene, index) => prepare(scene, look, index, chosen.length));
  document.body.offsetHeight; // lays the page out, which makes the browser fetch the fonts it needs
  await document.fonts.ready;
  await Promise.all([...document.images].map((image) => image.decode()));
  scenes.forEach((made) => made.measure());

  window.seek = (time) => {
    const now = still ? 1e6 : time;
    const current = scenes.findLast((made) => made.scene.start <= now) ?? scenes[0];
    for (const made of scenes) made.node.style.visibility = made === current ? "visible" : "hidden";
    return drawScene(current, now).join(" ");
  };
  scale();
  addEventListener("resize", scale);
  window.seek(0);
  window.ready = true;
} catch (error) {
  window.failed = error.message || "unknown error";
}
