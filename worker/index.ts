/** Cloudflare Worker entry point for the vinext-starter template. */
import { handleImageOptimization, DEFAULT_DEVICE_SIZES, DEFAULT_IMAGE_SIZES } from "vinext/server/image-optimization";
import handler from "vinext/server/app-router-entry";

interface Env {
  ASSETS: Fetcher;
  DB: D1Database;
  /** Public HTTPS origin exposed by Cloudflare Tunnel in hosted environments. */
  RAG_API_ORIGIN?: string;
  /** Server-side only key injected into requests to the protected FastAPI origin. */
  RAG_API_KEY?: string;
  IMAGES: {
    input(stream: ReadableStream): {
      transform(options: Record<string, unknown>): {
        output(options: { format: string; quality: number }): Promise<{ response(): Response }>;
      };
    };
  };
}

interface ExecutionContext {
  waitUntil(promise: Promise<unknown>): void;
  passThroughOnException(): void;
}

// Image security config. SVG sources with .svg extension auto-skip the
// optimization endpoint on the client side (served directly, no proxy).
// To route SVGs through the optimizer (with security headers), set
// dangerouslyAllowSVG: true in next.config.js and uncomment below:
// const imageConfig: ImageConfig = { dangerouslyAllowSVG: true };

const worker = {
  async fetch(request: Request, env: Env, ctx: ExecutionContext): Promise<Response> {
    const url = new URL(request.url);

    // Keep the browser on the same origin. In local development this forwards
    // to FastAPI directly; in Cloudflare set RAG_API_ORIGIN as a runtime secret
    // to the hostname published by Cloudflare Tunnel.
    if (url.pathname === "/api" || url.pathname.startsWith("/api/")) {
      const apiOrigin = (env.RAG_API_ORIGIN || "http://127.0.0.1:8000").replace(/\/$/, "");
      const upstreamUrl = new URL(`${apiOrigin}${url.pathname}${url.search}`);
      const upstreamRequest = new Request(upstreamUrl, request);

      upstreamRequest.headers.delete("host");
      upstreamRequest.headers.delete("cf-connecting-ip");
      upstreamRequest.headers.delete("x-forwarded-for");
      if (env.RAG_API_KEY) {
        upstreamRequest.headers.set("X-API-Key", env.RAG_API_KEY);
      }

      try {
        return await fetch(upstreamRequest, { redirect: "manual" });
      } catch (error) {
        console.error("RAG API proxy request failed", error);
        return Response.json(
          { detail: "RAG 后端当前不可用，请确认本机服务和安全隧道正在运行。" },
          { status: 502 },
        );
      }
    }

    if (url.pathname === "/_vinext/image") {
      const allowedWidths = [...DEFAULT_DEVICE_SIZES, ...DEFAULT_IMAGE_SIZES];
      return handleImageOptimization(request, {
        fetchAsset: (path) => env.ASSETS.fetch(new Request(new URL(path, request.url))),
        transformImage: async (body, { width, format, quality }) => {
          const result = await env.IMAGES.input(body).transform(width > 0 ? { width } : {}).output({ format, quality });
          return result.response();
        },
      }, allowedWidths);
    }

    return handler.fetch(request, env, ctx);
  },
};

export default worker;
