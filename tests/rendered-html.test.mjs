import assert from "node:assert/strict";
import { access, readFile } from "node:fs/promises";
import test from "node:test";

const root = new URL("../", import.meta.url);

async function render(pathname = "/") {
  const workerUrl = new URL("../dist/server/index.js", import.meta.url);
  workerUrl.searchParams.set("test", `${process.pid}-${Date.now()}`);
  const { default: worker } = await import(workerUrl.href);
  return worker.fetch(
    new Request(new URL(pathname, "http://localhost"), { headers: { accept: "text/html" } }),
    { ASSETS: { fetch: async () => new Response("Not found", { status: 404 }) } },
    { waitUntil() {}, passThroughOnException() {} },
  );
}

test("server-renders the enterprise knowledge copilot", async () => {
  const response = await render();
  assert.equal(response.status, 200);
  assert.match(response.headers.get("content-type") ?? "", /^text\/html\b/i);
  const html = await response.text();
  assert.match(html, /<title>Enterprise Knowledge Copilot｜企业研发知识智能助手<\/title>/i);
  assert.match(html, /<meta name="description" content="面向企业研发团队的知识服务平台/);
  assert.match(html, /<link rel="canonical" href="https:\/\/ai\.mroningstarblush\.top\/?"/);
  assert.match(html, /property="og:image" content="https:\/\/ai\.mroningstarblush\.top\/og\.png"/);
  assert.match(html, /application\/ld\+json/);
  assert.match(html, /WebApplication/);
  assert.match(html, /企业研发知识智能助手/);
  assert.match(html, /正在验证企业身份/);
  assert.doesNotMatch(html, /codex-preview|Your site is taking shape/);
});

test("publishes crawler rules and the canonical sitemap", async () => {
  const [robotsResponse, sitemapResponse] = await Promise.all([
    render("/robots.txt"),
    render("/sitemap.xml"),
  ]);

  assert.equal(robotsResponse.status, 200);
  const robots = await robotsResponse.text();
  assert.match(robots, /User-Agent: \*/i);
  assert.match(robots, /Disallow: \/api\//i);
  assert.match(robots, /Sitemap: https:\/\/ai\.mroningstarblush\.top\/sitemap\.xml/i);

  assert.equal(sitemapResponse.status, 200);
  const sitemap = await sitemapResponse.text();
  assert.match(sitemap, /<loc>https:\/\/ai\.mroningstarblush\.top<\/loc>/i);
  assert.match(sitemap, /<changefreq>weekly<\/changefreq>/i);
});

test("starter preview is fully removed", async () => {
  const [page, layout, packageJson] = await Promise.all([
    readFile(new URL("app/page.tsx", root), "utf8"),
    readFile(new URL("app/layout.tsx", root), "utf8"),
    readFile(new URL("package.json", root), "utf8"),
  ]);
  assert.match(page, /Enterprise Knowledge Copilot/);
  assert.match(page, /让研发知识可检索、可追溯、可复用/);
  assert.match(page, /企业知识中心/);
  assert.match(page, /\/api\/auth\/login/);
  assert.match(page, /\/api\/admin\/invitations/);
  assert.match(page, /RAG 与模型微调有什么本质区别/);
  assert.match(page, /\/api\/documents/);
  assert.match(page, /\/api\/chat/);
  assert.match(layout, /Enterprise Knowledge Copilot/);
  assert.doesNotMatch(packageJson, /react-loading-skeleton/);
  await assert.rejects(access(new URL("app/_sites-preview/SkeletonPreview.tsx", root)));
});
