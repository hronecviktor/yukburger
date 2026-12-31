// The page: a list of projects, and five steps for each. Texts from reviews only ever reach the page as text,
// never as HTML.

const top_ = document.getElementById("top");
const page = document.getElementById("page");
const message = document.getElementById("message");

const STEPS = { screenshots: "Screenshots", reviews: "Reviews", script: "Script", voice: "Voice", reel: "Reel" };
const TAGS = ["deadpan", "sighs", "sarcastic", "annoyed", "excited", "whispers", "laughs", "icy", "furious", "short pause", "long pause"];
const SENTIMENTS = ["positive", "mixed", "neutral", "negative"];
// Those that the voices speak.
const LANGUAGES = ("af ar as az be bg bn bs ca ceb cs cy da de el en es et fa fi fil fr ga gl gu ha he hi hr hu hy id is it ja jv ka kk kn ko ky "
  + "lb ln lt lv mk ml mr ms ne nl no ny pa pl ps pt ro ru sd sk sl so sr sv sw ta te th tr uk ur vi zh").split(" ");
const languageNames = new Intl.DisplayNames(["en"], { type: "language", fallback: "none" });

let project = null; // the open project, as the server last sent it
let voices = {}; // the name of each voice, and what it is like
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
  if (response.status === 401) location.reload(); // which shows the login page
  if (!response.ok) {
    throw new Error(typeof answer.detail === "string" ? answer.detail : `The server refused this (${response.status}).`);
  }
  return answer;
}

// Saves go out one after the other, so that a slow one can't overwrite a later one.
let saves = Promise.resolve();

function save(path, body, method = "PATCH") {
  saves = saves
    .then(() => call(method, `/projects/${project.id}${path}`, body))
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
  if (project && project.id === id) draw();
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
  leaveReel();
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
  page.replaceChildren(...{ screenshots: drawScreenshots, reviews: drawReviews, script: drawScript, voice: drawVoice, reel: drawReel }[place().step]());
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

function dollars(amount) {
  return amount > 0 && amount < 0.01 ? "less than $0.01" : `$${amount.toFixed(2)}`;
}

// A project in the list, where it and each of its reviews can be marked as posted.
function projectCard(item) {
  const { posts } = item;
  const count = el("summary", {});
  const mark = (ids, posted) => {
    posts.filter((post) => ids.includes(post.id)).forEach((post) => (post.posted = posted));
    refresh();
    saves = saves.then(() => call("PATCH", `/projects/${item.id}/posted`, { reviews: ids, posted })).catch(async (error) => {
      if (!place().id) await drawProjects().catch(() => {});
      say(`Not saved: ${error.message}`);
    });
  };
  const box = (id, label, ids) => {
    const input = el("input", { type: "checkbox", id, onchange: (event) => mark(ids, event.target.checked) });
    return { input, label: el("label", { className: "check small", htmlFor: id }, input, el("span", {}, label)) };
  };
  const whole = box(`posted-${item.id}`, posts.length > 1 ? "All posted" : "Posted", posts.map((post) => post.id));
  const each = posts.map((post) => box(`posted-${item.id}-${post.id}`, post.title || "Only stars", [post.id]));
  const spent = Object.values(item.spent).reduce((sum, amount) => sum + amount, 0);
  const card = el("div", { className: "shot" },
    el("a", { className: "shot", href: `#/${item.id}/${item.reviews ? "script" : "screenshots"}` },
      item.cover && el("img", { src: `/api/projects/${item.id}/screenshots/${item.cover}`, alt: "", loading: "lazy" }),
      el("strong", {}, item.name),
      el("span", { className: "soft small" }, item.reviews ? many(item.reviews, "review") : many(item.screenshots, "screenshot"))),
    posts.length ? whole.label : null,
    posts.length > 1 ? el("details", { className: "small" }, count, ...each.map(({ label }) => label)) : null,
    spent > 0 ? el("details", { className: "small" }, el("summary", {}, `Cost ${dollars(spent)}`),
      ...Object.entries(item.spent).map(([kind, amount]) => el("p", { className: "soft" }, `${capital(kind)}: ${dollars(amount)}`))) : null,
    el("div", {}, deleteButton(item.reviews ? `Delete with ${many(item.reviews, "review")}?` : "Really delete?", async () => {
      await call("DELETE", `/projects/${item.id}`);
      if (!place().id) await drawProjects();
    })));
  const refresh = () => {
    const done = posts.filter((post) => post.posted).length;
    whole.input.checked = posts.length > 0 && done === posts.length;
    whole.input.indeterminate = done > 0 && done < posts.length;
    each.forEach(({ input }, index) => (input.checked = posts[index].posted));
    count.textContent = `${done} of ${posts.length} posted`;
    card.classList.toggle("posted", whole.input.checked);
  };
  refresh();
  return card;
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
    el("div", { className: "shots" }, ...all.map(projectCard)),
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

// The language found in the screenshot, or another one when that was wrong.
function languagePicker(id, text, path, name) {
  const codes = new Set([...LANGUAGES, text.language]);
  const named = [...codes].map((code) => [code, languageName(code)]).sort((one, other) => one[1].localeCompare(other[1]));
  return el("select", { id, className: "voice", "aria-label": name && `Language of ${name}`, onchange: (event) => save(path, { language: event.target.value }).then(draw) },
    ...named.map(([code, language]) => el("option", { value: code, selected: code === text.language }, language)));
}

function textFields(text, id, path) {
  return {
    words: speechBox(`${id}-text`, "Text", text.text, (value) => save(path, { text: value })).box,
    language: field("Language", `${id}-language`, languagePicker(`${id}-language`, text, path)),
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
  const notes = Object.fromEntries(project.reviews.map((review) => [review.id, el("div", { hidden: true })]));
  call("GET", `/projects/${project.id}/duplicates`).then((found) => {
    for (const [id, places] of Object.entries(found)) {
      const texts = places.flatMap(({ project: other, name, number, posted }, index) => [
        index ? ", " : "", el("a", { href: `#/${other}/reviews` }, other === project?.id ? `review ${number} here` : `${name}, review ${number}`),
        posted ? " (posted)" : " (not posted yet)"]);
      notes[id]?.replaceChildren(el("p", { className: "note" }, "You already have this review: ", ...texts, "."));
      if (notes[id]) notes[id].hidden = false;
    }
  }).catch((error) => say(error.message));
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
      el("div", { className: "parts" }, head, notes[review.id], parts));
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
    ...Object.entries(voices).map(([voice, like]) => el("option", { value: voice, selected: voice === line.voice }, `${capital(voice)}: ${like}`)));
}

// The narrator speaks the language of the review.
function lineLanguage(id, review, speaker) {
  if (speaker === "narrator") return el("span", { className: "soft small" }, languageName(review.intro.language));
  const path = `/reviews/${review.id}${speaker === "owner" ? "/reply" : ""}`;
  return languagePicker(`${id}-language`, partOf(review, speaker), path, nameOf(review, speaker));
}

// What "Write the script" still has to do.
function unwritten() {
  let count = 0;
  for (const review of project.reviews.filter((review) => review.include)) {
    if (review.outdated) count++;
    if (review.reply?.include && review.reply.outdated) count++;
    if (project.narrator && review.unintroduced) count++;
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
        lineLanguage(id, review, speaker)),
      again),
    speech.box,
    el("div", { className: "tags" }, ...TAGS.map((tag) => el("button", { onmousedown: keepCursor, onclick: () => insert(tag) }, tag))));
  if (speaker === "narrator") {
    part.append(note(() => (current(review.id) ?? review).unintroduced, "The review is in another language now. Write the script again to update this."));
  } else {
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
  const recast = el("button", {
    className: "paid", hidden: !used.some((review) => !review.posted && (review.line || review.reply?.line)),
    onclick: () => run(recast, "Picking…", () => call("POST", `/projects/${project.id}/voices`)),
  }, "Pick other voices");
  const refresh = () => {
    const count = unwritten();
    status.textContent = count ? `${many(count, "line")} to write.` : "The script is ready.";
    write.hidden = !count;
    next.hidden = Boolean(count);
  };
  refresh();
  refreshers.push(refresh);
  return [
    el("div", { className: "row between" },
      el("label", { className: "check", htmlFor: "narrator" },
        el("input", {
          type: "checkbox", id: "narrator", checked: project.narrator,
          onchange: (event) => save("", { narrator: event.target.checked }).then(draw),
        }),
        el("span", {}, "A narrator introduces each review")),
      recast),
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
    el("span", { className: "soft small" }, seconds, older ? " · earlier wording" : "", take.language && take.language !== line.language ? ` · in ${languageName(take.language)}` : ""),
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
        lineLanguage(id, review, speaker)),
      record),
    chosen
      ? el("p", { className: "heard", lang: line.language },
          ...chosen.words.flatMap((word) => [el("span", { "data-file": chosen.file, "data-start": String(word.start) }, word.text), " "]))
      : el("p", { className: "soft" }, line.speech),
    el("ul", { className: "takes" }, ...line.takes.map((take, index) => takeRow(line, take, index + 1, path, id))),
    note(() => now().takes.length > 0 && !now().recorded, "The words, tags, voice or language have changed since this was recorded."));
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
  const next = el("button", { className: "main", onclick: () => go(project.id, "reel") }, "Go to the reel");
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
    next.hidden = todo.length > 0 || written > 0;
  };
  refresh();
  refreshers.push(refresh);
  setTimeout(showPlaying); // once this is on the page
  return [
    ...project.reviews.filter((review) => lines.some((entry) => entry.review === review)).map((review) =>
      el("article", { className: "review" },
        el("a", { href: shotUrl(review.screenshot), target: "_blank" }, el("img", { src: shotUrl(review.screenshot), alt: "Screenshot of the review" })),
        el("div", { className: "parts" }, ...lines.filter((entry) => entry.review === review).map(voiceCard)))),
    el("div", { className: "bar" }, status, el("div", { className: "row" }, all, record, next)),
  ];
}

// ---- Step 5: reel

const BACKGROUNDS = ["mustard", "ketchup", "pickle", "onion", "bun"];
const sound = new Audio();
let reelId = null; // which reel is shown, "all" for the combined one
let shownFormat = "reel";
let reelView = 0; // counts up when the screen is left or redrawn, so that late answers don't end up on it

function reelsOf() {
  const used = project.reviews.filter((review) => review.include);
  if (project.look.combined) return used.length ? [{ id: "all", title: "All reviews", reviews: used }] : [];
  return used.map((review, index) => ({ id: review.id, title: `${index + 1}. ${review.text.trim() || review.author || "Only stars"}`, reviews: [review] }));
}

function isPosted(reel) {
  return reel.reviews.every((review) => review.posted);
}

function postedSwitch(reel) {
  return el("label", { className: "check", htmlFor: "posted" },
    el("input", {
      type: "checkbox", id: "posted", checked: isPosted(reel),
      onchange: (event) => save("/posted", { reviews: reel.reviews.map((review) => review.id), posted: event.target.checked }).then(draw),
    }),
    el("span", {}, "Posted", el("span", { className: "soft small" }, " also shown in the list of projects")));
}

function leaveReel() {
  sound.pause();
  reelView++;
}

function reelPath(id) {
  return `/projects/${project.id}/reels/${id}`;
}

// The preview: the same page that makes the video, in a frame, with the mixed sound as its clock.
function preview(reel, data) {
  const isPost = shownFormat === "post";
  const isCover = shownFormat === "cover";
  let scene = 0;
  const source = () => `reel.html?project=${project.id}&reel=${reel.id}&format=${shownFormat}&scene=${scene}`;
  const frame = el("iframe", { src: source(), title: `Preview of the ${shownFormat}`, className: isPost ? "post" : "" });
  const tabs = el("div", { className: "row", role: "group", "aria-label": "Preview" }, ...["reel", "cover", "post"].map((format) =>
    el("button", { className: "small", "aria-pressed": String(format === shownFormat), onclick: () => { shownFormat = format; draw(); } }, capital(format))));
  const controls = el("div", { className: "row" });
  if (isCover) {
    controls.append(el("span", { className: "soft small" }, "Choose this file as the cover when you upload the reel."));
    return el("div", { className: "preview" }, tabs, frame, controls);
  }
  if (isPost) {
    if (reel.reviews.length > 1) {
      const count = el("span", {}, `1 of ${reel.reviews.length}`);
      const turn = (by) => () => {
        scene = (scene + by + reel.reviews.length) % reel.reviews.length;
        frame.src = source();
        count.textContent = `${scene + 1} of ${reel.reviews.length}`;
      };
      controls.append(el("button", { className: "small", onclick: turn(-1) }, "Previous"), count, el("button", { className: "small", onclick: turn(1) }, "Next"));
    }
    return el("div", { className: "preview" }, tabs, frame, controls);
  }
  sound.src = `/api${reelPath(reel.id)}/sound?${Date.now()}`;
  const slider = el("input", { type: "range", id: "seek", min: 0, max: data.seconds, step: 0.01, value: 0, "aria-label": "Position" });
  const clock = el("span", { className: "soft small clock" });
  const button = el("button", { onclick: () => (sound.paused ? sound.play().catch((error) => error.name !== "AbortError" && say("The sound can't be played.")) : sound.pause()) }, "Play");
  const mine = reelView;
  const show = () => {
    frame.contentWindow?.seek?.(sound.currentTime);
    slider.value = sound.currentTime;
    clock.textContent = `${sound.currentTime.toFixed(1)} / ${data.seconds.toFixed(1)} s`;
  };
  const tick = () => {
    if (mine !== reelView) return;
    show();
    if (!sound.paused) requestAnimationFrame(tick);
  };
  sound.onplay = () => { button.textContent = "Pause"; tick(); };
  sound.onpause = () => (button.textContent = "Play");
  sound.onseeked = tick;
  slider.addEventListener("input", () => (sound.currentTime = Number(slider.value)));
  show();
  controls.append(button, slider, clock);
  return el("div", { className: "preview" }, tabs, frame, controls);
}

function lookOf(reel) {
  return project.looks[reel.id] ?? project.look;
}

function saveLook(reel, change) {
  return save(project.looks[reel.id] ? `/reels/${reel.id}/look` : "/look", change).then(draw);
}

function lookSwitch(reel, key, label, hint) {
  const id = `look-${key}`;
  return el("label", { className: "check", htmlFor: id },
    el("input", { type: "checkbox", id, checked: lookOf(reel)[key], onchange: (event) => saveLook(reel, { [key]: event.target.checked }) }),
    el("span", {}, label, hint ? el("span", { className: "soft small" }, ` ${hint}`) : null));
}

function ownLookSwitch(reel) {
  return el("label", { className: "check", htmlFor: "own-look" },
    el("input", {
      type: "checkbox", id: "own-look", checked: Boolean(project.looks[reel.id]),
      onchange: (event) => (event.target.checked
        ? save(`/reels/${reel.id}/look`, {})
        : save(`/reels/${reel.id}/look`, undefined, "DELETE")).then(draw),
    }),
    el("span", {}, "This reel has its own look", el("span", { className: "soft small" }, " the others keep that of the project")));
}

function musicPanel() {
  const { music } = project;
  const input = el("input", { type: "file", id: "music", accept: "audio/*", hidden: true, onchange: () => {
    const [file] = input.files;
    if (file) run(choose, "Adding…", () => call("POST", `/projects/${project.id}/music?name=${encodeURIComponent(file.name)}`, file));
  } });
  const choose = el("button", { onclick: () => input.click() }, music ? "Choose other music" : "Choose a file");
  return el("section", { className: "stack" },
    el("h2", {}, "Music under all reels of the project"),
    music
      ? el("div", { className: "row between" }, el("span", { className: "file" }, music.name), deleteButton("Really delete?", () => call("DELETE", `/projects/${project.id}/music`)))
      : el("p", { className: "soft small" }, "Use only music you have the rights to. You can also leave this empty and add music in Instagram when you post."),
    music ? field("Loudness", "level", el("select", { onchange: (event) => save("/music", { level: event.target.value }).then(draw) },
      ...["quiet", "normal", "loud"].map((level) => el("option", { value: level, selected: level === music.level }, capital(level))))) : null,
    el("div", {}, choose, input));
}

function subtitleFields(reel) {
  const lines = heardLines().filter(({ review, line }) => reel.reviews.some((one) => one.id === review.id) && line.language !== "en");
  if (!lookOf(reel).subtitles) return null;
  if (!lines.length) return el("p", { className: "soft small" }, "This reel is in English already, so it gets no subtitles.");
  const missing = heardLines().filter(({ line }) => line.language !== "en" && !line.subtitle).length;
  const button = el("button", { className: "paid", onclick: () => run(button, "Translating…", () => call("POST", `/projects/${project.id}/subtitles`)) },
    `Write subtitles for ${many(missing, "line")}`);
  return el("div", { className: "stack" }, ...lines.filter(({ line }) => line.subtitle).map(({ review, speaker, line }) => {
    const id = `sub-${review.id}-${speaker}`;
    const box = speechBox(id, `Subtitle for ${nameOf(review, speaker)}`, line.subtitle, (value) =>
      save(`/lines/${review.id}/${speaker}`, { subtitle: value.trim() || null }).then(draw));
    return el("div", {}, el("span", { className: "soft small" }, `Subtitle for ${nameOf(review, speaker)}`), box.box);
  }), missing ? button : null);
}

function exportPanel(reel, data) {
  const all = reelsOf();
  const todo = all.filter((one) => !isPosted(one));
  const make = (button, reels) => run(button, "Starting…", async () => {
    const timer = { done: 0 };
    const poll = setInterval(async () => {
      const progress = await call("GET", "/progress").catch(() => 0);
      const which = reels.length > 1 ? `${timer.done + 1} of ${reels.length}, ` : "";
      if (timer.done < reels.length) button.textContent = `Making ${which}${Math.round(progress * 100)}%`;
    }, 700);
    try {
      for (const one of reels) {
        await call("POST", `${reelPath(one.id)}/export`);
        timer.done++;
      }
    } finally {
      clearInterval(poll);
    }
  });
  const one = el("button", { className: "main", onclick: () => make(one, [reel]) }, data.files.length ? "Make it again" : "Make the video and post");
  const every = el("button", { className: "paid", onclick: () => make(every, todo) },
    todo.length < all.length ? `Make the ${todo.length} not posted yet` : `Make all ${all.length}`);
  const download = el("button", { className: "paid", onclick: () => run(download, "Packing…", async () =>
    el("a", { href: `/api${reelPath(reel.id)}/download`, download: "" }).click()) }, "Download all with the caption");
  return el("section", { className: "stack" },
    el("h2", {}, "Files"),
    data.files.length && !data.current ? el("p", { className: "note" }, "Something has changed since these were made.") : null,
    data.files.length
      ? el("ul", { className: "files" }, ...data.files.map((file) =>
          el("li", {}, el("a", { href: `/api/projects/${project.id}/exports/${file}`, download: file }, file))))
      : el("p", { className: "soft small" }, "An MP4 for the reel, and JPEGs for its cover and the post."),
    data.files.length ? download : null,
    el("div", { className: "row" }, one, todo.length > 1 ? every : null),
    postedSwitch(reel));
}

function captionPanel(reel, data) {
  const { box, area, repaint } = speechBox("caption", "Caption", data.caption, (value) => save(`/reels/${reel.id}`, { caption: value }));
  const write = el("button", { className: "small paid", onclick: () => run(write, "Writing…", async () => {
    const answer = await call("POST", `${reelPath(reel.id)}/caption`);
    area.value = answer.caption;
    repaint();
  }) }, data.caption ? "Write another" : "Write a caption");
  const copy = (text) => el("button", { className: "small", onclick: async (event) => {
    const button = event.target;
    try {
      await navigator.clipboard.writeText(text());
      button.textContent = "Copied";
    } catch {
      say("The browser didn't allow copying. Select the text and copy it yourself.");
    }
  } }, "Copy");
  return el("section", { className: "stack" },
    el("div", { className: "row between" }, el("h2", {}, "Caption"), el("div", { className: "row" }, write, copy(() => area.value))),
    box,
    el("h2", {}, "Alt text for the post"),
    ...data.alt.map((text) => el("div", { className: "alt" }, el("p", { className: "small" }, text), copy(() => text))));
}

function drawReel() {
  const reels = reelsOf();
  if (!reels.length) {
    return [el("p", {}, "There are no reviews to show yet. ", el("a", { href: `#/${project.id}/reviews` }, "Go to the reviews"))];
  }
  const reel = reels.find((one) => one.id === reelId) ?? reels.find((one) => !isPosted(one)) ?? reels[0];
  reelId = reel.id;
  leaveReel();
  const mine = reelView;
  const left = el("div", {}, el("p", { className: "soft" }, "Loading the preview…"));
  const right = el("div", { className: "stack" });
  const unrecorded = heardLines().filter(({ review, line }) => reel.reviews.some((one) => one.id === review.id) && !line.recorded).length;
  const settings = el("section", { className: "stack" },
    reels.length > 1 ? field("Reel", "which", el("select", { onchange: (event) => { reelId = event.target.value; draw(); } },
      ...reels.map((one) => el("option", { value: one.id, selected: one === reel },
        `${isPosted(one) ? "✓ Posted: " : ""}${one.title.length > 60 ? `${one.title.slice(0, 60)}…` : one.title}`)))) : null,
    project.look.combined || reels.length > 1 ? el("label", { className: "check", htmlFor: "combined" },
      el("input", { type: "checkbox", id: "combined", checked: project.look.combined, onchange: (event) => save("/look", { combined: event.target.checked }).then(draw) }),
      el("span", {}, "All reviews in one reel", el("span", { className: "soft small" }, " and a carousel"))) : null,
    el("h2", {}, project.looks[reel.id] ? "Look of this reel" : reels.length > 1 ? "Look of the whole project" : "Look"),
    reels.length > 1 || project.looks[reel.id] ? ownLookSwitch(reel) : null,
    lookSwitch(reel, "original", "Show the original screenshot", "names stay visible in it"),
    lookSwitch(reel, "names", "Show names and places"),
    lookSwitch(reel, "reply_at_once", "Show the reply right away", "instead of when the owner speaks"),
    lookSwitch(reel, "as_read", "Show the text as it is read", "word by word, not in an original screenshot"),
    lookSwitch(reel, "dark", "Dark card"),
    lookSwitch(reel, "captions", "Captions", "word by word"),
    lookSwitch(reel, "subtitles", "English subtitles"),
    subtitleFields(reel),
    field("Background", "background", el("select", { onchange: (event) => saveLook(reel, { background: event.target.value }) },
      ...BACKGROUNDS.map((name) => el("option", { value: name, selected: name === lookOf(reel).background }, capital(name))))));
  right.append(settings, musicPanel());
  if (unrecorded) {
    right.prepend(el("p", { className: "note" }, `${many(unrecorded, "line")} changed or not recorded yet. `, el("a", { href: `#/${project.id}/voice` }, "Go to the voices")));
  }
  call("GET", reelPath(reel.id)).then((data) => {
    if (mine !== reelView) return;
    left.replaceChildren(preview(reel, data));
    right.append(exportPanel(reel, data), captionPanel(reel, data));
  }).catch((error) => {
    if (mine === reelView) left.replaceChildren(el("p", { className: "note" }, error.message));
  });
  return [el("div", { className: "reel" }, left, right)];
}

// ---- Start

window.addEventListener("hashchange", open);
try {
  voices = await call("GET", "/voices");
  await open();
} catch (error) {
  say(error.message);
}
