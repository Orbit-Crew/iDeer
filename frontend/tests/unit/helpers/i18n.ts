import { enUS, zhCN, type Locale, type Translations } from "@/core/i18n";
import type { I18nContextType } from "@/core/i18n/context";

const translations: Record<Locale, Translations> = {
  "en-US": enUS,
  "zh-CN": zhCN,
};

/**
 * Build a full `useI18n()` mock from the real locale objects, so tests never
 * drift when new translation keys are added.
 */
export function createI18nMock(locale: Locale = "en-US"): {
  useI18n: () => I18nContextType;
} {
  return {
    useI18n: () => ({
      locale,
      setLocale: () => {},
      t: translations[locale],
    }),
  };
}
