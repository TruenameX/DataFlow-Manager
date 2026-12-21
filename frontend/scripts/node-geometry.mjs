// Run from frontend with the local Chromium. Bundle only in memory, no API or stand.
import { build } from "vite";
import { chromium } from "@playwright/test";
import assert from "node:assert/strict";
import { resolve } from "node:path";
const bundle = await build({
  define: { "process.env.NODE_ENV": JSON.stringify("production") },
  logLevel: "error",
  build: {
    write: false,
    lib: {
      entry: resolve("scripts/node-geometry.jsx"),
      formats: ["iife"],
      name: "Fixture",
    },
  },
});
const assets = [bundle].flat().flatMap((b) => b.output);
const browser = await chromium.launch();
let cases = 0;
try {
  for (const deviceScaleFactor of [1, 2]) {
    const page = await browser.newPage({
      deviceScaleFactor,
      viewport: { width: 1440, height: 900 },
    });
    await page.route("**/*", (route) => route.abort());
    const errors = [];
    page.on("pageerror", (error) => errors.push(error.message));
    await page.setContent(
      '<div id="root" style="width:100%;height:100vh"></div>',
    );
    await page.addStyleTag({
      content: assets.find((a) => a.fileName.endsWith(".css")).source,
    });
    await page.addScriptTag({
      content: assets.find((a) => a.type === "chunk").code,
    });
    for (const theme of ["light", "dark"])
      for (const scale of [1, 1.25, 1.5])
        for (const zoom of [1, 0.6, 1.5])
          for (const [count, long] of [
            [4, false],
            [0, false],
            [5, true],
            [8, false],
            [14, false],
            [24, false],
            [25, false],
            [15, false],
            [16, false],
            [17, false],
          ]) {
            const config = {
              theme,
              scale,
              zoom,
              count,
              long,
              deviceScaleFactor,
            };
            const issues = await page.evaluate(measure, config);

            if (issues.length)
              await page.screenshot({
                path: "test-results/node-geometry-failure.png",
              });
            if (
              process.env.UAT_SCREENSHOTS &&
              deviceScaleFactor === 2 &&
              scale === 1 &&
              zoom === 1 &&
              count === 4
            )
              await page.screenshot({
                path: `../tests/v054/st05/st06/UAT-001-${theme}.png`,
                clip: { x: 705, y: 530, width: 650, height: 300 },
              });
            assert.deepEqual(
              issues,
              [],
              JSON.stringify({ config, issues: issues.slice(0, 8) }),
            );
            cases++;
          }
    assert.deepEqual(errors, []);
    await page.close();
  }
  console.log("PASS", cases, "profiles, 13 node types, 14 edges");
} finally {
  await browser.close();
}

async function measure(config) {
  window.draw(config);
  await document.fonts.ready;
  for (let i = 0; i < 5; i++) await new Promise(requestAnimationFrame);
  const problems = [];
  const nodes = document.querySelectorAll(".react-flow__node");
  if (nodes.length !== 14) throw Error("missing nodes " + nodes.length);
  const rect = (e) => e.getBoundingClientRect();
  const overlaps = (a, b) =>
    a.left < b.right &&
    a.right > b.left &&
    a.top < b.bottom &&
    a.bottom > b.top;
  function lines(el) {
    const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
    const result = [];
    while (walker.nextNode()) {
      const range = new Range();
      range.selectNodeContents(walker.currentNode);
      result.push(...range.getClientRects());
    }
    return result;
  }
  for (const node of nodes) {
    const id = node.dataset.id;
    const box = rect(node);
    if (
      Math.abs(box.width - 224 * config.scale * config.zoom) > 1 ||
      devicePixelRatio !== config.deviceScaleFactor
    )
      problems.push(id + " scale");
    if (!config.long && box.height > 260 * config.scale * config.zoom)
      problems.push(id + " layout height");
    const heading = rect(node.querySelector(".pipeline-node-heading"));
    const schema = node.querySelector(".pipeline-node-columns");
    const ports = rect(node.querySelector(".pipeline-node-ports"));
    if (
      ports.top < heading.bottom - 0.01 ||
      ports.bottom > rect(schema).top + 0.01
    )
      problems.push(id + " section order");
    for (const row of schema.querySelectorAll("div")) {
      const name = rect(row.querySelector("span")),
        type = rect(row.querySelector("small"));
      if (overlaps(name, type)) problems.push(id + " name/type overlap");
    }
    const labels = [...node.querySelectorAll(".pipeline-port-label span")];
    const expected = ["Join", "Union"].includes(id)
      ? ["left", "right"]
      : ["Source", "Other"].includes(id)
        ? []
        : ["in"];
    if (labels.map((l) => l.textContent).join() !== expected.join())
      problems.push(id + " labels");
    for (const label of labels)
      for (const r of lines(label)) {
        if (r.top < heading.bottom)
          problems.push([
            id,
            label.textContent,
            "heading",
            r.top,
            heading.bottom,
          ]);
        if (lines(schema).some((s) => overlaps(r, s)))
          problems.push([
            id,
            label.textContent,
            "schema",
            r.top,
            rect(schema).top,
          ]);
        if (
          labels.some(
            (l) => l !== label && lines(l).some((s) => overlaps(r, s)),
          )
        )
          problems.push(id + " labels overlap");
      }
    for (const r of lines(node))
      if (
        r.left < box.left - 1 ||
        r.right > box.right + 1 ||
        r.top < box.top - 1 ||
        r.bottom > box.bottom + 1
      )
        problems.push(id + " clipping");
    const suffix = {
      4: "+1 атрибут",
      5: "+2 атрибута",
      8: "+5 атрибутов",
      14: "+11 атрибутов",
      24: "+21 атрибут",
      25: "+22 атрибута",
      15: "+12 атрибутов",
      16: "+13 атрибутов",
      17: "+14 атрибутов",
    }[config.count];
    if (
      suffix &&
      schema.querySelector(":scope > small")?.textContent !== suffix
    )
      problems.push(id + " count");
    if (!config.count && schema.textContent.includes("+"))
      problems.push(id + " unexpected count");
    if (!config.count && !schema.textContent.includes("Настройте компонент"))
      problems.push(id + " empty");
    const handles = [...node.querySelectorAll(".react-flow__handle")];
    if (handles.length !== expected.length + Number(id !== "Target"))
      problems.push(id + " handles");
    for (const h of handles) {
      const b = rect(h),
        port = h.dataset.handleid;
      const label = labels.find((l) => l.textContent === port);
      const y = b.top + b.height / 2;
      if (
        Math.abs(
          b.left + b.width / 2 - (port === "out" ? box.right : box.left),
        ) > 2 ||
        y < heading.bottom ||
        y > rect(schema).top
      )
        problems.push(id + " port " + port);
      if (label && Math.abs(y - (rect(label).top + rect(label).height / 2)) > 1)
        problems.push(id + " alignment");
    }
  }
  const edges = document.querySelectorAll(".react-flow__edge");
  if (edges.length !== 14) problems.push("edges " + edges.length);
  for (const edge of edges) {
    const [id, port] = edge.dataset.id.split("-");
    const path = edge.querySelector(".react-flow__edge-path");
    for (const [source, handle, offset] of [
      [port === "right" ? "Other" : "Source", "out", 0],
      [id, port, path.getTotalLength()],
    ]) {
      const h = rect(
        document.querySelector(
          '[data-nodeid="' + source + '"][data-handleid="' + handle + '"]',
        ),
      );
      const p = path
        .getPointAtLength(offset)
        .matrixTransform(path.getScreenCTM());
      if (
        Math.abs(p.y - h.top - h.height / 2) > 2 ||
        Math.abs(p.x - (handle === "out" ? h.right : h.left)) > 2
      )
        problems.push([
          source,
          handle,
          "edge",
          p.x,
          p.y,
          h.left,
          h.top,
          h.width,
        ]);
    }
  }
  return problems;
}
