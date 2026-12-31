// The page: a list of projects, and four steps for each. Texts from reviews only ever reach the page as text,
// never as HTML.

const top_ = document.getElementById("top");
const page = document.getElementById("page");
const message = document.getElementById("message");

const STEPS = { screenshots: "Screenshots", reviews: "Reviews", script: "Script", voice: "Voice" };
const TAGS = ["deadpan", "sighs", "sarcastic", "annoyed", "excited", "whispers", "laughs", "icy", "furious", "short pause", "long pause"];
const SENTIMENTS = ["positive", "mixed", "neutral", "negative"];
const languageNames = new Intl.DisplayNames(["en"], { type: "language", fallback: "none" });

let project = null; // the open project, as the server last sent it
let voices = [];
let refreshers = []; // update the notes on the page after a save, without redrawing what is being edited
let busy = false;

// ---- Building blocks

function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (value === undefined || value === false) continue;
    if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else if (key in node && key !== "list") node[key] = value;
    else node.setAttribute(key, value === true ? "" : value);
  }
  node.append(...children.filter((child) => child !== null && child !== undefined));
  return node;
}

function say(text) {
  message.replaceChildren(el("span", {}, text), el("button", { onclick: () => (message.hidden = true) }, "Close"));
  message.hidden = false;
}

function languageName(code) {
  try {
    return languageNames.of(code) ?? "unknown";
  } catch {
    return "unknown";
  }
}

function many(count, noun) {
  return `${count} ${noun}${count === 1 ? "" : "s"}`;
}

// A small delete button that has to be pressed twice.
function deleteButton(question, work) {
  const button = el("button", { className: "small", onclick: () => {
    if (button.dataset.sure) {
      run(button, "Deleting…", work);
      return;
    }
    button.dataset.sure = "yes";
    button.textContent = question;
  } }, "Delete");
  return button;
}

function capital(word) {
  return word[0].toUpperCase() + word.slice(1);
}

// ---- Talking to the server

async function call(method, path, body) {
  const image = body instanceof Blob;
  let response;
  try {
    response = await fetch(`/api${path}`, {
      method,
      headers: body === undefined ? {} : { "Content-Type": image ? body.type || "application/octet-stream" : "application/json" },
      body: body === undefined || image ? body : JSON.stringify(body),
    });
  } catch {
    throw new Error("The yukburger server isn't answering. Is it still running?");
  }
  const answer = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(typeof answer.detail === "string" ? answer.detail : `The server refused this (${response.status}).`);
  }
  return answer;
}

// Saves go out one after the other, so that a slow one can't overwrite a later one.
let saves = Promise.resolve();

function save(path, body) {
  saves = saves
    .then(() => call("PATCH", `/projects/${project.id}${path}`, body))
    .then((answer) => {
      if (answer.id !== project?.id) return;
      project = answer;
      refreshers.forEach((refresh) => refresh());
    })
    .catch((error) => say(`Not saved: ${error.message}`));
  return saves;
}

// Runs something slow, with its button showing what is going on, and redraws the page afterwards.
async function run(button, label, work) {
  if (busy) return;
  busy = true;
  const before = button.textContent;
  button.textContent = label;
  document.querySelectorAll("button.main, button.paid").forEach((other) => (other.disabled = true));
  message.hidden = true;
  const id = project?.id;
  let problem = null;
  try {
    await saves;
    await work();
  } catch (error) {
    problem = error;
  }
  busy = false;
  button.textContent = before;
  // Leaving the field that is being edited saves it, before the redraw replaces it.
  document.activeElement?.blur();
  await saves;
  if (id && project?.id === id) {
    try {
      project = await call("GET", `/projects/${id}`);
    } catch (error) {
      problem ??= error;
    }
  }
  if (project?.id === id) draw();
  if (problem) say(problem.message);
}

// ---- Getting around: #/ is the list, #/<project>/<step> a step

function place() {
  const [, id, step] = location.hash.split("/");
  return { id: id || null, step: step in STEPS ? step : "screenshots" };
}

function go(id, step) {
  const hash = `#/${id}/${step}`;
  if (location.hash === hash) draw();
  else location.hash = hash;
}

async function open() {
  stop();
  document.activeElement?.blur();
  await saves;
  const { id } = place();
  try {
    if (!id) {
      project = null;
      await drawProjects();
      return;
    }
    if (project?.id !== id) project = await call("GET", `/projects/${id}`);
    draw();
  } catch (error) {
    project = null;
    drawTop();
    page.replaceChildren(el("p", {}, "This project can't be opened. ", el("a", { href: "#/" }, "Back to all projects")));
    say(error.message);
  }
  window.scrollTo(0, 0);
}

function drawTop() {
  const { step } = place();
  const parts = [el("a", { className: "brand", href: "#/" }, "yukburger")];
  if (project) {
    parts.push(
      el("input", {
        type: "text", id: "project-name", className: "name", value: project.name, "aria-label": "Project name",
        onchange: (event) => save("", { name: event.target.value.trim() || "Untitled" }),
      }),
      el("nav", { "aria-label": "Steps" }, ...Object.entries(STEPS).map(([key, name]) =>
        el("a", { href: `#/${project.id}/${key}`, "aria-current": key === step && "step" }, name))),
    );
  }
  top_.replaceChildren(...parts);
  document.title = project ? `${project.name} · yukburger` : "yukburger";
}

function draw() {
  refreshers = [];
  drawTop();
  page.replaceChildren(...{ screenshots: drawScreenshots, reviews: drawReviews, script: drawScript, voice: drawVoice }[place().step]());
}

// ---- Projects

function dropZone(title, onfiles) {
  const input = el("input", { type: "file", id: "files", accept: "image/png,image/jpeg,image/webp", multiple: true, hidden: true });
  const button = el("button", { className: "main", onclick: () => input.click() }, "Choose screenshots");
  const zone = el("div", { className: "drop" }, el("h2", {}, title), button, input,
    el("p", { className: "soft small" }, "Or drop them here, or paste one. PNG, JPEG or WebP, up to 10 MB each."));
  const take = (files) => {
    const images = [...files].filter((file) => file.type.startsWith("image/"));
    if (images.length) onfiles(images, button);
    else say("There are no images in there.");
  };
  zone.take = take;
  input.addEventListener("change", () => take(input.files));
  zone.addEventListener("dragover", (event) => { event.preventDefault(); zone.classList.add("over"); });
  zone.addEventListener("dragleave", () => zone.classList.remove("over"));
  zone.addEventListener("drop", (event) => { event.preventDefault(); zone.classList.remove("over"); take(event.dataTransfer.files); });
  return zone;
}

document.addEventListener("paste", (event) => {
  const zone = document.querySelector(".drop");
  if (zone && event.clipboardData.files.length) zone.take(event.clipboardData.files);
});

async function upload(id, files) {
  // One at a time, so that they stay in the order they were chosen.
  for (const file of files) await call("POST", `/projects/${id}/screenshots`, file);
}

async function drawProjects() {
  const all = await call("GET", "/projects");
  drawTop();
  page.replaceChildren(
    dropZone("Start a new project", (files, button) => run(button, "Adding…", async () => {
      const date = new Date().toLocaleDateString("en", { day: "numeric", month: "long", year: "numeric" });
      const { id } = await call("POST", "/projects", { name: `Reviews ${date}` });
      go(id, "screenshots");
      await upload(id, files);
      project = await call("GET", `/projects/${id}`);
      draw();
    })),
    ...(all.length ? [el("h1", {}, "Projects")] : []),
    el("div", { className: "shots" }, ...all.map((item) =>
      el("a", { className: "shot", href: `#/${item.id}/${item.reviews ? "script" : "screenshots"}` },
        item.cover && el("img", { src: `/api/projects/${item.id}/screenshots/${item.cover}`, alt: "", loading: "lazy" }),
        el("strong", {}, item.name),
        el("span", { className: "soft small" }, item.reviews ? many(item.reviews, "review") : many(item.screenshots, "screenshot"))))),
  );
}

// ---- Step 1: screenshots

function shotUrl(file) {
  return `/api/projects/${project.id}/screenshots/${file}`;
}

function drawScreenshots() {
  const unread = project.screenshots.filter((shot) => !shot.read).length;
  const found = (file) => project.reviews.filter((review) => review.screenshot === file).length;
  const read = el("button", {
    className: "main", disabled: !unread,
    onclick: () => run(read, `Reading ${many(unread, "screenshot")}…`, async () => {
      await call("POST", `/projects/${project.id}/read`);
      go(project.id, "reviews");
    }),
  }, "Read the reviews");
  return [
    dropZone("Add screenshots", (files, button) => run(button, "Adding…", () => upload(project.id, files))),
    el("div", { className: "shots" }, ...project.screenshots.map((shot) =>
      el("div", { className: "shot" },
        el("a", { href: shotUrl(shot.file), target: "_blank" }, el("img", { src: shotUrl(shot.file), alt: "Screenshot" })),
        el("div", { className: "row between small" },
          el("span", { className: "soft" }, shot.read ? many(found(shot.file), "review") : "Not read yet"),
          deleteButton(found(shot.file) ? `Delete with ${many(found(shot.file), "review")}?` : "Really delete?",
            () => call("DELETE", `/projects/${project.id}/screenshots/${shot.file}`)))))),
    el("div", { className: "bar" },
      el("p", {}, unread ? `${many(unread, "screenshot")} to read.` : project.screenshots.length ? "All screenshots are read." : "Add a screenshot to begin."),
      unread || !project.reviews.length ? read : el("button", { className: "main", onclick: () => go(project.id, "reviews") }, "Go to the reviews")),
  ];
}

// ---- Step 2: reviews

function field(label, id, input) {
  input.id = id;
  return el("label", { htmlFor: id }, el("span", {}, label), input);
}

function note(show, text) {
  const node = el("p", { className: "note" }, text);
  const refresh = () => (node.hidden = !show());
  refresh();
  refreshers.push(refresh);
  return node;
}

function current(id) {
  return project.reviews.find((review) => review.id === id);
}

function speechBox(id, label, value, onchange) {
  const paint = el("div", { className: "paint", "aria-hidden": "true" });
  const area = el("textarea", { id, value, rows: 1, "aria-label": label, spellcheck: false });
  const repaint = () => {
    const pieces = area.value.split(/(\[[^[\]]*\])/);
    paint.replaceChildren(...pieces.map((piece, index) => (index % 2 ? el("mark", {}, piece) : piece)), "​");
  };
  area.addEventListener("input", repaint);
  area.addEventListener("change", () => onchange(area.value));
  repaint();
  return { box: el("div", { className: "speech" }, paint, area), area, repaint };
}

function textFields(text, id, path) {
  const languageLabel = el("span", {}, `Language: ${languageName(text.language)}`);
  const language = el("input", {
    type: "text", id: `${id}-language`, value: text.language, maxLength: 3,
    oninput: (event) => (languageLabel.textContent = `Language: ${languageName(event.target.value.trim())}`),
    onchange: (event) => {
      const code = event.target.value.trim().toLowerCase();
      if (languageName(code) === "unknown") say(`"${code}" is not a language code. Use one such as en, sk or cs.`);
      else save(path, { language: code });
    },
  });
  return {
    words: speechBox(`${id}-text`, "Text", text.text, (value) => save(path, { text: value })).box,
    language: el("label", { htmlFor: language.id }, languageLabel, language),
    sentiment: field("Sentiment", `${id}-sentiment`, el("select", { onchange: (event) => save(path, { sentiment: event.target.value }) },
      ...SENTIMENTS.map((name) => el("option", { value: name, selected: name === text.sentiment }, name)))),
  };
}

function includeBox(label, id, path, included, card) {
  card.classList.toggle("out", !included);
  return el("label", { className: "check", htmlFor: id },
    el("input", {
      type: "checkbox", id, checked: included,
      onchange: (event) => { card.classList.toggle("out", !event.target.checked); save(path, { include: event.target.checked }); },
    }), el("span", {}, label));
}

function drawReviews() {
  if (!project.reviews.length) {
    return [el("p", {}, project.screenshots.some((shot) => shot.read) ? "No reviews were found in the screenshots. " : "No screenshots have been read yet. ",
      el("a", { href: `#/${project.id}/screenshots` }, "Go to the screenshots"))];
  }
  const last = project.reviews.length - 1;
  const cards = project.reviews.map((review, index) => {
    const path = `/reviews/${review.id}`;
    const id = `r-${review.id}`;
    const card = el("article", { className: "review", "aria-label": `Review ${index + 1}` });
    const move = (to) => (event) => run(event.target, "Moving…", () => call("POST", `/projects/${project.id}${path}/move`, { to }));
    const plain = (label, key) => field(label, `${id}-${key}`, el("input", {
      type: "text", value: review[key] ?? "", onchange: (event) => save(path, { [key]: event.target.value.trim() || null }),
    }));
    const text = textFields(review, id, path);
    const parts = el("div", { className: "parts" },
      el("div", { className: "part" },
        review.cut_off ? el("p", { className: "note" }, "The text is cut off in the screenshot. Complete it here if you know the rest.") : null,
        review.translated_from ? el("p", { className: "soft small" }, `Translated by Google from ${languageName(review.translated_from)}. It is read as shown.`) : null,
        text.words,
        el("div", { className: "fields" },
          field("Stars", `${id}-stars`, el("select", { onchange: (event) => save(path, { stars: Number(event.target.value) || null }) },
            el("option", { value: "" }, "not shown"),
            ...[1, 2, 3, 4, 5].map((count) => el("option", { value: count, selected: review.stars === count }, "★".repeat(count))))),
          text.language, text.sentiment, plain("Name", "author"), plain("Place", "place"), plain("Age", "age"))));
    if (review.reply) {
      const reply = textFields(review.reply, `${id}-reply`, `${path}/reply`);
      const part = el("div", { className: "part owner" });
      part.append(
        el("div", { className: "row between" }, el("h2", {}, "The owner's reply"),
          includeBox("Read the reply", `${id}-reply-include`, `${path}/reply`, review.reply.include, part)),
        ...(review.reply.cut_off ? [el("p", { className: "note" }, "The reply is cut off in the screenshot.")] : []),
        reply.words, el("div", { className: "fields" }, reply.language, reply.sentiment));
      parts.append(part);
    }
    const head = el("div", { className: "row between" },
      includeBox(`Use review ${index + 1}`, `${id}-include`, path, review.include, card),
      el("div", { className: "row" },
        el("button", { className: "small", disabled: index === 0, onclick: move(index - 1), "aria-label": `Move review ${index + 1} up` }, "Up"),
        el("button", { className: "small", disabled: index === last, onclick: move(index + 1), "aria-label": `Move review ${index + 1} down` }, "Down")));
    card.append(
      el("a", { href: shotUrl(review.screenshot), target: "_blank" }, el("img", { src: shotUrl(review.screenshot), alt: `Screenshot of review ${index + 1}` })),
      el("div", { className: "parts" }, head, parts));
    return card;
  });
  return [
    ...cards,
    el("div", { className: "bar" }, el("p", {}, "Changes are saved as you go."),
      el("button", { className: "main", onclick: () => go(project.id, "script") }, "Go to the script")),
  ];
}

// ---- Step 3: script

function partOf(review, speaker) {
  return speaker === "owner" ? review.reply : review;
}

function lineOf(review, speaker) {
  return speaker === "narrator" ? review.intro : partOf(review, speaker).line;
}

function speakersOf(review) {
  return [project.narrator && "narrator", "reviewer", review.reply?.include && "owner"].filter(Boolean);
}

function nameOf(review, speaker) {
  return { narrator: "Narrator", reviewer: review.author ?? "Reviewer", owner: "Owner" }[speaker];
}

function voicePicker(id, line, name, path) {
  return el("select", { id, className: "voice", "aria-label": `Voice of ${name}`, onchange: (event) => save(path, { voice: event.target.value }) },
    ...voices.map((voice) => el("option", { value: voice, selected: voice === line.voice }, capital(voice))));
}

// What "Write the script" still has to do.
function unwritten() {
  let count = 0;
  for (const review of project.reviews.filter((review) => review.include)) {
    if (review.outdated) count++;
    if (review.reply?.include && review.reply.outdated) count++;
    if (project.narrator && !review.intro) count++;
  }
  return count;
}

function lineCard(review, speaker) {
  const name = nameOf(review, speaker);
  const line = lineOf(review, speaker);
  const part = el("div", { className: `part ${speaker}` });
  if (!line) {
    const text = speaker === "narrator" ? "No intro yet." : partOf(review, speaker).outdated ? partOf(review, speaker).text : "Only stars, so there is nothing to say.";
    part.append(el("h2", {}, name), el("p", { className: "soft" }, text));
    return part;
  }
  const id = `l-${review.id}-${speaker}`;
  const path = `/lines/${review.id}/${speaker}`;
  const speech = speechBox(`${id}-speech`, `What ${name} says`, line.speech, (value) => save(path, { speech: value }));
  const insert = (tag) => {
    const { area } = speech;
    area.focus();
    area.setRangeText(`[${tag}] `, area.selectionStart, area.selectionEnd, "end");
    speech.repaint();
    save(path, { speech: area.value });
  };
  // Pressing a tag must not move the cursor out of the text.
  const keepCursor = (event) => event.preventDefault();
  const again = el("button", { className: "small paid", onclick: () => run(again, "Writing…", () => call("POST", `/projects/${project.id}${path}/rewrite`)) }, "Try other tags");
  if (speaker === "narrator") again.textContent = "Write another";
  part.append(
    el("div", { className: "row between" },
      el("div", { className: "row" }, el("h2", {}, name), voicePicker(`${id}-voice`, line, name, path),
        el("span", { className: "soft small" }, languageName(line.language))),
      again),
    speech.box,
    el("div", { className: "tags" }, ...TAGS.map((tag) => el("button", { onmousedown: keepCursor, onclick: () => insert(tag) }, tag))));
  if (speaker !== "narrator") {
    const now = () => partOf(current(review.id) ?? review, speaker);
    part.append(
      note(() => now().outdated, "The review has changed since this was written. Write the script again to update it."),
      note(() => !now().outdated && now().reworded, "This doesn't say the same words as the review. That's fine if you meant it."));
  }
  return part;
}

function drawScript() {
  const used = project.reviews.filter((review) => review.include);
  if (!used.length) {
    return [el("p", {}, "There are no reviews to read aloud yet. ", el("a", { href: `#/${project.id}/reviews` }, "Go to the reviews"))];
  }
  const status = el("p", {});
  const write = el("button", {
    className: "main",
    onclick: () => run(write, `Writing ${many(unwritten(), "line")}…`, () => call("POST", `/projects/${project.id}/script`)),
  }, "Write the script");
  const next = el("button", { className: "main", onclick: () => go(project.id, "voice") }, "Go to the voices");
  const refresh = () => {
    const count = unwritten();
    status.textContent = count ? `${many(count, "line")} to write.` : "The script is ready.";
    write.hidden = !count;
    next.hidden = Boolean(count);
  };
  refresh();
  refreshers.push(refresh);
  return [
    el("label", { className: "check", htmlFor: "narrator" },
      el("input", {
        type: "checkbox", id: "narrator", checked: project.narrator,
        onchange: (event) => save("", { narrator: event.target.checked }).then(draw),
      }),
      el("span", {}, "A narrator introduces each review")),
    ...used.map((review) => {
      const speakers = speakersOf(review);
      return el("article", { className: "review" },
        el("a", { href: shotUrl(review.screenshot), target: "_blank" }, el("img", { src: shotUrl(review.screenshot), alt: "Screenshot of the review" })),
        el("div", { className: "parts" }, ...speakers.map((speaker) => lineCard(review, speaker))));
    }),
    el("div", { className: "bar" }, status, write, next),
  ];
}

// ---- Step 4: voice

const PAUSE = 600; // milliseconds between two lines
const player = new Audio();
let playlist = []; // files still to play, the current one first
let pause = 0;

function play(files) {
  stop();
  playlist = files;
  if (!playlist.length) return;
  player.src = `/api/projects/${project.id}/takes/${playlist[0]}`;
  player.play().catch((error) => {
    // Pressing stop, or another play button, also ends up here.
    if (error.name === "AbortError") return;
    stop();
    say("This recording can't be played.");
  });
  showPlaying();
  requestAnimationFrame(follow);
}

function stop() {
  clearTimeout(pause);
  player.pause();
  playlist = [];
  showPlaying();
}

player.addEventListener("ended", () => {
  const rest = playlist.slice(1);
  if (rest.length) pause = setTimeout(() => play(rest), PAUSE);
  else stop();
});

// Marks what is playing on the page, wherever that is after a redraw.
function showPlaying() {
  for (const button of document.querySelectorAll("button[data-play]")) {
    const on = button.dataset.play === "all" ? playlist.length > 0 : button.dataset.play === playlist[0];
    button.textContent = on ? "Stop" : button.dataset.play === "all" ? "Play all" : "Play";
  }
  for (const take of document.querySelectorAll(".take")) take.classList.toggle("on", take.dataset.file === playlist[0]);
  if (!playlist.length) document.querySelectorAll(".heard .said").forEach((word) => word.classList.remove("said"));
}

// Lights up the words as they are spoken.
function follow() {
  if (!playlist.length) return;
  for (const word of document.querySelectorAll(".heard span")) {
    word.classList.toggle("said", word.dataset.file === playlist[0] && Number(word.dataset.start) <= player.currentTime);
  }
  requestAnimationFrame(follow);
}

// Every line that is heard, in order, as the server sees it now.
function heardLines() {
  return project.reviews.filter((review) => review.include).flatMap((review) =>
    speakersOf(review).map((speaker) => ({ review, speaker, line: lineOf(review, speaker) })).filter(({ line }) => line));
}

function chosenFiles() {
  return heardLines().map(({ line }) => line.take).filter(Boolean);
}

function recordPath({ review, speaker }) {
  return `/projects/${project.id}/lines/${review.id}/${speaker}/record`;
}

function takeRow(line, take, number, path, group) {
  const seconds = take.words.length ? `${take.words.at(-1).end.toFixed(1)} s` : "";
  const older = take.speech !== line.speech;
  return el("li", { className: "take", "data-file": take.file },
    el("button", { className: "small", "data-play": take.file, onclick: () => (playlist[0] === take.file ? stop() : play([take.file])) }, "Play"),
    el("label", { className: "check", htmlFor: `take-${take.file}` },
      el("input", {
        type: "radio", id: `take-${take.file}`, name: group, checked: line.take === take.file,
        onchange: () => save(path, { take: take.file }).then(draw),
      }),
      el("span", {}, `Take ${number}, ${capital(take.voice)}`)),
    el("span", { className: "soft small" }, seconds, older ? " · earlier wording" : ""),
    deleteButton("Really delete?", () => {
      if (playlist[0] === take.file) stop();
      return call("DELETE", `/projects/${project.id}/takes/${take.file}`);
    }));
}

function voiceCard(entry) {
  const { review, speaker, line } = entry;
  const name = nameOf(review, speaker);
  const id = `v-${review.id}-${speaker}`;
  const path = `/lines/${review.id}/${speaker}`;
  const chosen = line.takes.find((take) => take.file === line.take);
  const record = el("button", { className: "small paid", onclick: () => run(record, "Recording…", () => call("POST", recordPath(entry))) },
    line.takes.length ? "Record another take" : "Record");
  const now = () => lineOf(current(review.id) ?? review, speaker) ?? line;
  return el("div", { className: `part ${speaker}` },
    el("div", { className: "row between" },
      el("div", { className: "row" }, el("h2", {}, name), voicePicker(`${id}-voice`, line, name, path),
        el("span", { className: "soft small" }, languageName(line.language))),
      record),
    chosen
      ? el("p", { className: "heard", lang: line.language },
          ...chosen.words.flatMap((word) => [el("span", { "data-file": chosen.file, "data-start": String(word.start) }, word.text), " "]))
      : el("p", { className: "soft" }, line.speech),
    el("ul", { className: "takes" }, ...line.takes.map((take, index) => takeRow(line, take, index + 1, path, id))),
    note(() => now().takes.length > 0 && !now().recorded, "The words, tags or voice have changed since this was recorded."));
}

function drawVoice() {
  const lines = heardLines();
  if (!lines.length) {
    return [el("p", {}, "There is no script to record yet. ", el("a", { href: `#/${project.id}/script` }, "Go to the script"))];
  }
  const missing = () => heardLines().filter(({ line }) => !line.recorded);
  const status = el("p", {});
  const record = el("button", { className: "main", onclick: () => {
    const todo = missing();
    let done = 0;
    run(record, `Recording 1 of ${todo.length}…`, async () => {
      for (const entry of todo) {
        record.textContent = `Recording ${++done} of ${todo.length}…`;
        await call("POST", recordPath(entry));
      }
    });
  } });
  const all = el("button", { "data-play": "all", onclick: () => (playlist.length ? stop() : play(chosenFiles())) }, "Play all");
  const refresh = () => {
    const todo = missing();
    const letters = todo.reduce((sum, { line }) => sum + line.speech.length, 0);
    const written = unwritten();
    status.textContent = todo.length
      ? `${many(todo.length, "line")} to record, ${letters.toLocaleString("en")} characters.`
      : written ? `${many(written, "line")} still to write in the script.` : "Every line is recorded.";
    record.hidden = !todo.length;
    if (!busy) record.textContent = `Record ${many(todo.length, "line")}`;
    all.disabled = !chosenFiles().length;
  };
  refresh();
  refreshers.push(refresh);
  setTimeout(showPlaying); // once this is on the page
  return [
    ...project.reviews.filter((review) => lines.some((entry) => entry.review === review)).map((review) =>
      el("article", { className: "review" },
        el("a", { href: shotUrl(review.screenshot), target: "_blank" }, el("img", { src: shotUrl(review.screenshot), alt: "Screenshot of the review" })),
        el("div", { className: "parts" }, ...lines.filter((entry) => entry.review === review).map(voiceCard)))),
    el("div", { className: "bar" }, status, el("div", { className: "row" }, all, record)),
  ];
}

// ---- Start

window.addEventListener("hashchange", open);
try {
  voices = await call("GET", "/voices");
  await open();
} catch (error) {
  say(error.message);
}
