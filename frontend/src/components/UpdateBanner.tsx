import React from 'react';
import { RefreshCw, X } from 'lucide-react';
import { AppVersionInfo } from '../types';

interface UpdateBannerProps {
  currentVersion: string;
  updateInfo: AppVersionInfo;
  onUpdate: () => void;
  onDismiss: () => void;
}

export const UpdateBanner: React.FC<UpdateBannerProps> = ({
  currentVersion,
  updateInfo,
  onUpdate,
  onDismiss,
}) => {
  const hasNewVersion = updateInfo.version !== currentVersion;
  const message = hasNewVersion
    ? updateInfo.latest_title
      ? `Update available (v${updateInfo.version}): ${updateInfo.latest_title}`
      : `Update available (v${updateInfo.version})`
    : 'A new app update is available — click Update to refresh.';

  return (
    <div
      role="status"
      aria-live="polite"
      className="sticky top-0 z-50 w-full bg-cyan-700 dark:bg-cyan-800 text-white border-b border-cyan-500/60 shadow-md"
    >
      <div className="max-w-[1400px] mx-auto px-4 py-2 flex items-center justify-between gap-3 text-xs sm:text-sm">
        <div className="flex items-center gap-2 min-w-0">
          <RefreshCw className="w-4 h-4 flex-shrink-0 text-cyan-200" />
          <span className="font-medium truncate">{message}</span>
        </div>
        <div className="flex items-center gap-2 flex-shrink-0">
          <button
            type="button"
            onClick={onUpdate}
            className="inline-flex items-center gap-1.5 px-3 py-1 rounded-md bg-white text-cyan-900 hover:bg-cyan-50 font-semibold text-xs transition-colors shadow-xs"
          >
            <RefreshCw className="w-3.5 h-3.5" />
            Update
          </button>
          <button
            type="button"
            onClick={onDismiss}
            aria-label="Dismiss update notice"
            title="Dismiss"
            className="p-1 rounded-md text-cyan-100 hover:text-white hover:bg-cyan-600/60 transition-colors"
          >
            <X className="w-4 h-4" />
          </button>
        </div>
      </div>
    </div>
  );
};
