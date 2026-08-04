import type { Metadata } from "next";
import "./globals.css";

const siteUrl = "https://ai.mroningstarblush.top";
const title = "知流 AI｜人工智能专家知识库";
const description =
  "基于本地大模型、BGE-M3 混合检索、Reranker 与可验证引用的人工智能领域智能问答系统。";

export const metadata: Metadata = {
  metadataBase: new URL(siteUrl),
  title: {
    default: title,
    template: "%s｜知流 AI",
  },
  description,
  applicationName: "知流 AI",
  keywords: [
    "人工智能知识库",
    "RAG",
    "检索增强生成",
    "本地大模型",
    "Qwen",
    "BGE-M3",
    "AI 智能问答",
    "人工智能学习",
  ],
  authors: [{ name: "知流 AI" }],
  creator: "知流 AI",
  publisher: "知流 AI",
  category: "technology",
  alternates: { canonical: "/" },
  robots: {
    index: true,
    follow: true,
    googleBot: {
      index: true,
      follow: true,
      "max-image-preview": "large",
      "max-snippet": -1,
      "max-video-preview": -1,
    },
  },
  openGraph: {
    type: "website",
    locale: "zh_CN",
    url: siteUrl,
    siteName: "知流 AI",
    title,
    description,
    images: [
      {
        url: "/og.png",
        width: 1729,
        height: 910,
        alt: "知流 AI 人工智能专家知识库",
      },
    ],
  },
  twitter: {
    card: "summary_large_image",
    title,
    description,
    images: ["/og.png"],
  },
  icons: { icon: "/favicon.svg", shortcut: "/favicon.svg" },
};

const structuredData = {
  "@context": "https://schema.org",
  "@type": "WebApplication",
  name: "知流 AI",
  alternateName: "知流人工智能专家知识库",
  url: siteUrl,
  description,
  applicationCategory: "EducationalApplication",
  operatingSystem: "Web",
  inLanguage: "zh-CN",
  isAccessibleForFree: true,
  featureList: [
    "人工智能知识问答",
    "RAG 混合检索",
    "文档解析与语义切分",
    "可验证引用",
    "本地大模型生成",
  ],
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="zh-CN">
      <body>
        {children}
        <script
          type="application/ld+json"
          dangerouslySetInnerHTML={{ __html: JSON.stringify(structuredData) }}
        />
      </body>
    </html>
  );
}
