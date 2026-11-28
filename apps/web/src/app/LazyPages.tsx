import { lazy } from 'react';

export const Workbench = lazy(() =>
  import('../pages/Workbench').then((module) => ({ default: module.Workbench })),
);
export const SkillCenter = lazy(() =>
  import('../pages/SkillCenter').then((module) => ({ default: module.SkillCenter })),
);
export const SkillDetails = lazy(() =>
  import('../pages/SkillCenter').then((module) => ({ default: module.SkillDetails })),
);
export const AccountSettings = lazy(() =>
  import('../pages/AccountSettings').then((module) => ({ default: module.AccountSettings })),
);
export const ResearchDetail = lazy(() =>
  import('../pages/ResearchProjects').then((module) => ({ default: module.ResearchDetail })),
);
export const ResearchProjects = lazy(() =>
  import('../pages/ResearchProjects').then((module) => ({ default: module.ResearchProjects })),
);
export const ResearchSession = lazy(() =>
  import('../pages/ResearchSession').then((module) => ({ default: module.ResearchSession })),
);
export const Competitors = lazy(() =>
  import('../pages/Competitors').then((module) => ({ default: module.Competitors })),
);
export const Intelligence = lazy(() =>
  import('../pages/Intelligence').then((module) => ({ default: module.Intelligence })),
);
export const ReportCenter = lazy(() =>
  import('../pages/ReportCenter').then((module) => ({ default: module.ReportCenter })),
);
export const ReportDetail = lazy(() =>
  import('../pages/ReportCenter').then((module) => ({ default: module.ReportDetail })),
);
export const RunCenter = lazy(() =>
  import('../pages/RunCenter').then((module) => ({ default: module.RunCenter })),
);
export const RunDetail = lazy(() =>
  import('../pages/RunCenter').then((module) => ({ default: module.RunDetail })),
);
