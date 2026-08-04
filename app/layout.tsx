import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "知流 AI · 人工智能专家知识库",
  description: "覆盖机器学习、大模型、RAG、智能体与 AI 工程化的可解释专家知识库。",
  icons: { icon: "/favicon.svg", shortcut: "/favicon.svg" },
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="zh-CN">
      <body>{children}</body>
    </html>
  );
}
