/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import i18n from "i18next";
import { initReactI18next } from "react-i18next";
import ICU from "i18next-icu";
import { FALLBACK_LANGUAGE, LANGUAGE_STORAGE_KEY, SUPPORTED_LANGUAGES } from "../constants/language";
import { DEFAULT_NAMESPACE, NAMESPACES } from "../constants/namespaces";

import type { i18n as I18nInstance } from "i18next";

// Statically import every EN namespace. This was previously a dynamic
// `import("../locales/${lng}/${ns}.json")` plus `i18next-resources-to-backend`,
// but tsdown emitted the template literal as runtime string concatenation,
// and Vite (consuming the built i18n package) could not statically analyze
// it — so no locale JSON ever shipped in the apps/web/admin/space bundles
// and every key fell through as a literal. Static imports keep the keys
// in the chunk graph; other languages fall back to EN via fallbackLng.
import enAccessibility from "../locales/en/accessibility.json";
import enAuth from "../locales/en/auth.json";
import enAutomation from "../locales/en/automation.json";
import enCommon from "../locales/en/common.json";
import enCycle from "../locales/en/cycle.json";
import enEditor from "../locales/en/editor.json";
import enEmptyState from "../locales/en/empty-state.json";
import enHome from "../locales/en/home.json";
import enInbox from "../locales/en/inbox.json";
import enIntegration from "../locales/en/integration.json";
import enModule from "../locales/en/module.json";
import enNavigation from "../locales/en/navigation.json";
import enNotification from "../locales/en/notification.json";
import enPage from "../locales/en/page.json";
import enPowerK from "../locales/en/power-k.json";
import enProject from "../locales/en/project.json";
import enProjectSettings from "../locales/en/project-settings.json";
import enSettings from "../locales/en/settings.json";
import enStickies from "../locales/en/stickies.json";
import enTemplate from "../locales/en/template.json";
import enTour from "../locales/en/tour.json";
import enUpdate from "../locales/en/update.json";
import enWiki from "../locales/en/wiki.json";
import enWorkItem from "../locales/en/work-item.json";
import enWorkItemType from "../locales/en/work-item-type.json";
import enWorkflow from "../locales/en/workflow.json";
import enWorkspace from "../locales/en/workspace.json";
import enWorkspaceSettings from "../locales/en/workspace-settings.json";

const enResources = {
  accessibility: enAccessibility,
  auth: enAuth,
  automation: enAutomation,
  common: enCommon,
  cycle: enCycle,
  editor: enEditor,
  "empty-state": enEmptyState,
  home: enHome,
  inbox: enInbox,
  integration: enIntegration,
  module: enModule,
  navigation: enNavigation,
  notification: enNotification,
  page: enPage,
  "power-k": enPowerK,
  project: enProject,
  "project-settings": enProjectSettings,
  settings: enSettings,
  stickies: enStickies,
  template: enTemplate,
  tour: enTour,
  update: enUpdate,
  wiki: enWiki,
  "work-item": enWorkItem,
  "work-item-type": enWorkItemType,
  workflow: enWorkflow,
  workspace: enWorkspace,
  "workspace-settings": enWorkspaceSettings,
};

export const i18nInstance: I18nInstance = i18n.createInstance();

i18nInstance.use(ICU).use(initReactI18next);

const initialLng =
  typeof window !== "undefined" ? localStorage.getItem(LANGUAGE_STORAGE_KEY) || FALLBACK_LANGUAGE : FALLBACK_LANGUAGE;

export const initPromise = i18nInstance
  .init({
    lng: initialLng,
    fallbackLng: FALLBACK_LANGUAGE,
    supportedLngs: SUPPORTED_LANGUAGES.map((l) => l.value),
    ns: NAMESPACES,
    defaultNS: DEFAULT_NAMESPACE,
    fallbackNS: NAMESPACES.filter((ns) => ns !== DEFAULT_NAMESPACE),
    partialBundledLanguages: true,
    keySeparator: ".",
    nsSeparator: false,
    interpolation: { escapeValue: false },
    returnNull: false,
    returnEmptyString: false,
    returnObjects: false,
    react: { useSuspense: false },
    resources: {
      en: enResources,
    },
  })
  .then(() => i18nInstance.loadNamespaces(NAMESPACES));
