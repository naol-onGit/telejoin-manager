/**
 * Safe removal of application-owned runtime data.
 *
 * The Settings "Delete all local data" action stops the backend first, then
 * calls resetDataDirectory() to remove every entry inside the configured data
 * directory. Only the exact data directory children are touched; arbitrary
 * paths from the renderer are never accepted.
 */

import fs from "node:fs";
import os from "node:os";
import path from "node:path";

export interface DataResetResult {
  removed: string[];
  failed: string[];
}

export function isSafeDataDirectory(dataDir: string): boolean {
  if (typeof dataDir !== "string" || !dataDir.trim() || !path.isAbsolute(dataDir)) {
    return false;
  }
  const resolved = path.resolve(dataDir);
  const root = path.parse(resolved).root;
  if (resolved.toLowerCase() === root.toLowerCase()) {
    return false;
  }
  if (resolved.toLowerCase() === path.resolve(os.homedir()).toLowerCase()) {
    return false;
  }
  const relative = path.relative(root, resolved);
  if (!relative || relative.startsWith("..") || path.isAbsolute(relative)) {
    return false;
  }
  return resolved.split(path.sep).filter(Boolean).length >= 2;
}

export function resetDataDirectory(dataDir: string): DataResetResult {
  // Validate the raw argument before resolving it: path.resolve("") would
  // silently become the current working directory.
  if (!isSafeDataDirectory(dataDir)) {
    throw new Error("Refusing to delete an unsafe data directory path.");
  }
  const resolved = path.resolve(dataDir);

  let entries: string[];
  try {
    entries = fs.readdirSync(resolved);
  } catch (error) {
    if ((error as NodeJS.ErrnoException).code === "ENOENT") {
      return { removed: [], failed: [] };
    }
    throw error;
  }

  const removed: string[] = [];
  const failed: string[] = [];
  for (const entry of entries) {
    const target = path.join(resolved, entry);
    try {
      const stats = fs.lstatSync(target);
      if (stats.isSymbolicLink()) {
        fs.unlinkSync(target);
      } else {
        fs.rmSync(target, { recursive: true, force: true, maxRetries: 3, retryDelay: 100 });
      }
      removed.push(entry);
    } catch {
      failed.push(entry);
    }
  }
  return { removed, failed };
}
