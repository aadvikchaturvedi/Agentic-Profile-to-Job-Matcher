import type { Metadata } from "next";
import { connection } from "next/server";
import Sidebar from "@/components/Sidebar";
import Providers from "./providers";
import "./globals.css";

const title = "Job Extract | Match your resume to job listings";
const description =
  "Extract jobs from any public listings page and see how well each one matches your resume.";

export const metadata: Metadata = {
  metadataBase: new URL(process.env.NEXT_PUBLIC_SITE_URL || "http://localhost:3000"),
  title,
  description,
  openGraph: { title, description, url: "/", siteName: "Job Extract", type: "website" },
};

export default async function RootLayout({ children }: { children: React.ReactNode }) {
  // Render per request so scripts get that request's CSP nonce.
  await connection();
  return (
    <html lang="en">
      <body className="flex flex-col md:flex-row md:h-screen md:overflow-hidden">
        <a href="#content" className="skip-link">Skip to results</a>
        <Providers>
          <Sidebar />
          <main className="flex-1 min-w-0 flex flex-col md:overflow-hidden">{children}</main>
        </Providers>
      </body>
    </html>
  );
}
