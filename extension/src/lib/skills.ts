// One entry per skill: "Name|alias|alias". A leading "=" makes that spelling
// case-sensitive, for skills that are also ordinary words.
const RAW = `
Python;JavaScript|js;TypeScript|ts;Java;=Go|golang;Rust;C++|cpp;C#|csharp;Ruby;PHP;=Swift;Kotlin;Scala;=R;MATLAB;Perl;Dart;Elixir;Objective-C;VBA;Bash|shell scripting;PowerShell;SQL
React|react.js|reactjs;Angular|angularjs;Vue|vue.js|vuejs;Svelte;Next.js|nextjs;Node.js|nodejs|=Node;=Express|express.js;Django;Flask;FastAPI;=Spring|spring boot;Ruby on Rails|=Rails;Laravel;.NET|dotnet|asp.net;jQuery;HTML|html5;CSS|css3;Sass|scss;Tailwind|tailwindcss;Bootstrap;Redux;React Native;Flutter;iOS;Android
PostgreSQL|postgres;MySQL;MongoDB;Redis;Elasticsearch;SQLite;Oracle;SQL Server|mssql;Cassandra;DynamoDB;Snowflake;BigQuery;Redshift;Databricks
AWS|amazon web services;Azure;GCP|google cloud;Docker;Kubernetes|k8s;Terraform;Ansible;Jenkins;GitHub Actions;GitLab CI;CI/CD|continuous integration;Linux;Git;Kafka;RabbitMQ;GraphQL;=REST|rest api|rest apis|restful;gRPC;Microservices;Prometheus;Grafana;Datadog;Nginx
Machine Learning|ml;Deep Learning;NLP|natural language processing;Computer Vision;PyTorch;TensorFlow;scikit-learn|sklearn;pandas;NumPy;Spark|pyspark;Hadoop;Airflow;dbt;LLM|large language models;Data Analysis|data analytics;Data Engineering;Data Visualization;Statistics;A/B Testing;ETL;Tableau;Power BI|powerbi;Looker
=Excel|microsoft excel;PowerPoint;Microsoft Office|ms office;Google Sheets;Google Workspace;SharePoint;Jira;Confluence;Notion;Asana;Trello;Slack
Agile;Scrum;Kanban;Project Management;Program Management;Product Management;PMP;Stakeholder Management;Change Management;Process Improvement;Six Sigma;Lean;Risk Management;Business Analysis;Requirements Gathering;Strategic Planning;Budgeting;Vendor Management;Operations Management;Leadership;Team Management|people management;Mentoring;Coaching
Figma;Sketch;Adobe XD;Photoshop;Illustrator;InDesign;After Effects;Premiere Pro;UI Design|ui/ux;UX Design|user experience;UX Research|user research;Wireframing;Prototyping;Design Systems;Accessibility|wcag;Graphic Design;Typography;Branding;Video Editing;Photography;AutoCAD;SolidWorks;Revit;3D Modeling
SEO|search engine optimization;SEM;Google Analytics;Google Ads;Facebook Ads|meta ads;Content Marketing;Copywriting;Email Marketing;Social Media Marketing|social media;Digital Marketing;Marketing Strategy;Market Research;Public Relations;Event Planning;HubSpot;Mailchimp;WordPress;Shopify;E-commerce|ecommerce;CRM;Salesforce
Sales;Business Development;Account Management;Lead Generation;Cold Calling;Negotiation;Customer Service;Customer Success;Customer Support|technical support;Zendesk;Retail;Merchandising;Inventory Management;Point of Sale
Accounting;Bookkeeping;Financial Analysis;Financial Modeling;Financial Reporting;Forecasting;Accounts Payable;Accounts Receivable;Payroll;Auditing|audit;Taxation|tax preparation;GAAP;IFRS;QuickBooks;SAP;NetSuite;Xero;CPA;Compliance;Anti-Money Laundering|aml;Underwriting;Insurance
Recruiting|recruitment|talent acquisition;Onboarding;Employee Relations;Performance Management;HRIS;Workday;Training|training and development;Benefits Administration
Patient Care;Nursing;Registered Nurse|rn;CPR|bls;EMR|ehr|electronic medical records;Epic Systems|epic emr;Phlebotomy;Medical Coding|icd-10;HIPAA;Pharmacy;Clinical Research;Physical Therapy;Mental Health;Counseling;Social Work;Case Management
Teaching;Curriculum Development|curriculum design;Lesson Planning;Classroom Management;Special Education;Tutoring;E-learning|elearning;Research;Academic Writing
Logistics;Supply Chain|supply chain management;Procurement;Warehouse Management|warehousing;Forklift|forklift operation;Shipping and Receiving;Quality Assurance|qa;Quality Control;Manufacturing;CNC;Welding;Electrical;Plumbing;HVAC;Carpentry;Construction Management;Preventive Maintenance;OSHA;Food Safety|servsafe;Cooking|food preparation;Bartending;Housekeeping;CDL;Security Clearance
Cybersecurity|information security;Penetration Testing;SIEM;SOC 2;ISO 27001;Network Security;Networking|tcp/ip;Cisco;Active Directory;VMware;ITIL;Help Desk;Windows Server;Cloud Security;Unit Testing;Test Automation;Selenium;Cypress;Playwright;Jest
Communication|communication skills;Writing;Editing;Proofreading;Translation;Presentation|presentation skills|public speaking;Problem Solving;Time Management;Data Entry;Administrative Support;Scheduling;Legal Research;Contract Management;Paralegal
Spanish;French;German;Mandarin;Hindi;Arabic;Portuguese;Japanese;Korean;Italian
`;

const escape = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
// Whole words only, and aware of +, # and ., so Java isn't found in JavaScript
// and C isn't found in C++. A full stop ending a sentence is still a boundary.
const bounded = (s: string) => `(?<![\\p{L}\\p{N}+#]|[\\p{L}\\p{N}][.])${escape(s)}(?![\\p{L}\\p{N}+#]|\\.[\\p{L}\\p{N}])`;

interface Skill {
  name: string;
  patterns: RegExp[];
}

const SKILLS: Skill[] = RAW.trim()
  .split(/[;\n]/)
  .map((entry) => {
    const forms = entry.split("|");
    return {
      name: forms[0].replace(/^=/, ""),
      patterns: forms.map((f) =>
        // "Go" and "R" need list-like surroundings: "Go, Rust" but not "Go to".
        f === "=Go" || f === "=R"
          ? new RegExp(`(?<=^|[,;/|•:(\\n]\\s*|\\band |\\bor )${f.slice(1)}(?=\\s*(?:[,;/|•).\\n]|$|and\\b|or\\b|programming))`, "mu")
          : f.startsWith("=")
            ? new RegExp(bounded(f.slice(1)), "u")
            : new RegExp(bounded(f), "iu"),
      ),
    };
  });

export function findSkills(text: string): string[] {
  return SKILLS.filter((s) => s.patterns.some((p) => p.test(text))).map((s) => s.name);
}

/** The usual spelling of a skill someone typed, or their own if it isn't known. */
export function canonicalSkill(input: string): string {
  const typed = input.trim().replace(/\s+/g, " ").slice(0, 60);
  const known = SKILLS.find((s) => s.name.toLowerCase() === typed.toLowerCase());
  return known?.name ?? typed;
}

/** Skills in the text, including any the user added that we don't know. */
export function findSkillsWith(text: string, extra: string[]): string[] {
  const found = findSkills(text);
  const names = new Set(SKILLS.map((s) => s.name));
  const own = extra.filter((s) => !names.has(s) && new RegExp(bounded(s), "iu").test(text));
  return [...found, ...own];
}
