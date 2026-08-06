import type { Metadata } from "next";
import "./globals.css";

const siteUrl = "https://ai.mroningstarblush.top";
const title = "Enterprise Knowledge Copilot｜企业研发知识智能助手";
const description =
  "面向企业研发团队的知识服务平台，提供多知识域管理、混合检索、可验证引用与本地大模型问答。";

export const metadata: Metadata = {
  metadataBase: new URL(siteUrl),
  title: {
    default: title,
    template: "%s｜Enterprise Knowledge Copilot",
  },
  description,
  applicationName: "Enterprise Knowledge Copilot",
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
  authors: [{ name: "Enterprise Knowledge Copilot" }],
  creator: "Enterprise Knowledge Copilot",
  publisher: "Enterprise Knowledge Copilot",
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
    siteName: "Enterprise Knowledge Copilot",
    title,
    description,
    images: [
      {
        url: "/og.png",
        width: 1729,
        height: 910,
        alt: "Enterprise Knowledge Copilot 企业研发知识智能助手",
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
  name: "Enterprise Knowledge Copilot",
  alternateName: "企业研发知识智能助手",
  url: siteUrl,
  description,
  applicationCategory: "BusinessApplication",
  operatingSystem: "Web",
  inLanguage: "zh-CN",
  isAccessibleForFree: true,
  featureList: [
    "企业多知识域管理",
    "企业研发知识问答",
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
