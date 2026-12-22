/** Keeps a browser's password manager from filling in or offering to save a
 *  device or plugin login. */
export const PASSWORD_MANAGER_IGNORE = {
  "data-1p-ignore": true,
  "data-lpignore": "true",
  "data-bwignore": true,
} as const;
