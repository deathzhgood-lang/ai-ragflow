/** Cloudflare Worker entry point for the vinext-starter template. */
import { handleImageOptimization, DEFAULT_DEVICE_SIZES, DEFAULT_IMAGE_SIZES } from "vinext/server/image-optimization";
import handler from "vinext/server/app-router-entry";

// Image security config. SVG sources with .svg extension auto-skip the
// optimization endpoint on the client side (served directly, no proxy).
// To route SVGs through the optimizer (with security headers), set
// dangerouslyAllowSVG: true in next.config.js and uncomment below:
// const imageConfig: ImageConfig = { dangerouslyAllowSVG: true };

function imageOutputFormat(format: string): ImageOutputOptions["format"] {
  switch (format) {
    case "image/jpeg":
    case "image/png":
    case "image/gif":
    case "image/webp":
    case "image/avif":
    case "rgb":
    case "rgba":
      return format;
    default:
      return "image/webp";
  }
}

const worker = {
  async fetch(request: Request, env: Env, ctx: ExecutionContext): Promise<Response> {
    const url = new URL(request.url);
    const runtimeEnv = env || ({} as Env);

    // Keep the browser on the same origin. In local development this forwards
    // to FastAPI directly; in Cloudflare set RAG_API_ORIGIN as a runtime secret
    // to the hostname published by Cloudflare Tunnel.
    if (url.pathname === "/api" || url.pathname.startsWith("/api/")) {
      const apiOrigin = (runtimeEnv.RAG_API_ORIGIN || "http://127.0.0.1:8000").replace(/\/$/, "");
      const upstreamUrl = new URL(`${apiOrigin}${url.pathname}${url.search}`);
      const upstreamRequest = new Request(upstreamUrl, request);

      upstreamRequest.headers.delete("host");
      upstreamRequest.headers.delete("cf-connecting-ip");
      upstreamRequest.headers.delete("x-forwarded-for");
      upstreamRequest.headers.delete("x-forwarded-proto");
      upstreamRequest.headers.delete("expect");
      // Browser requests authenticate with the HttpOnly session cookie. Never
      // promote an untrusted browser header into the backend API-key identity.
      upstreamRequest.headers.delete("x-api-key");
      if (runtimeEnv.RAG_API_KEY) {
        upstreamRequest.headers.set("X-RAG-Service-Key", runtimeEnv.RAG_API_KEY);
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
        fetchAsset: (path) => runtimeEnv.ASSETS.fetch(new Request(new URL(path, request.url))),
        transformImage: async (body, { width, format, quality }) => {
          const result = await runtimeEnv.IMAGES.input(body).transform(width > 0 ? { width } : {}).output({
            format: imageOutputFormat(format),
            quality,
          });
          return result.response();
        },
      }, allowedWidths);
    }

    return handler.fetch(request, env, ctx);
  },
};

export default worker;
