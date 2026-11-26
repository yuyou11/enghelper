/* Build-time product variant.
 *
 * The source tree ships the student edition.  scripts/build_apk.sh overwrites
 * this file in the staged assets before packaging, so both editions can be
 * built from the same code without branching the UI code.
 *
 *   "student" — full app, check-in (打卡) enabled
 *   "teacher" — teacher edition, check-in removed
 */
window.ENGHELPER_VARIANT = "student";

/* Expose the variant on <html> before the first paint so variant-only CSS can
   hide elements (for example the check-in button) without a visible flash. */
document.documentElement.classList.add("variant-" + window.ENGHELPER_VARIANT);
