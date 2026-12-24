export type ComputeMode = 'local' | 'cloud_thin' | 'hybrid';
export type CloudProfile = 't4-16g' | 'l4-24g' | 'a100-80g';
export type ModelsCacheMode = 'auto' | 'hf_only' | 'drive_only' | 'refresh';
export type AccountRefreshTarget = 'colab' | 'flow' | 'libtv' | 'all';
export type LoginProvider = 'colab' | 'gflow' | 'gflow-cli' | 'libtv';
export type ActiveTab = 'overview' | 'setup';

export interface CachedModelItem {
  cache_key: string;
  source_repo?: string | null;
  total_bytes?: number | null;
  file_count?: number | null;
  cached_at?: string | null;
  present_in_drive?: boolean;
}

export interface BackendItem {
  id: string;
  name: string;
  installed: boolean;
  version?: string | null;
  path?: string | null;
  warning?: string | null;
  reason?: string | null;
}

export interface TierItem {
  id: string;
  display_name: string;
  approx_size: string;
  description: string;
  kind?: 'local' | 'cloud';
  total_count: number;
  installed_count: number;
  ready: boolean;
  active?: boolean;
  recommended?: boolean;
  cloud_covered?: boolean;
  status_label?: string;
}

export interface HardwareProfile {
  platform: string;
  arch: string;
  cpu_count: number;
  nvidia: boolean;
  apple_silicon: boolean;
  gpus: string[];
  gpu_name?: string | null;
  vram_gb?: number | null;
  ram_gb?: number | null;
  disk_free_gb?: number | null;
  disk_path?: string;
  summary: string;
}

export interface SetupRecommendation {
  hardware_class: string;
  tier_id: string;
  compute_mode: ComputeMode;
  use_gpu: boolean;
  cloud_ready: boolean;
  title: string;
  reason: string;
}

export interface PersistentSession {
  session_name?: string;
  gpu?: string;
  profile?: string;
  started_at?: string;
}

export interface ExtensionItem {
  id: string;
  plugin_dir: string;
  display_name: string;
  version: string;
  pinned_version?: string | null;
  description: string;
  platforms: string[];
  auth_hint: string;
  docs_url?: string;
  login_url?: string | null;
  download_url?: string | null;
  installed: boolean;
  managed: boolean;
  supported_on_current_platform?: boolean;
  runtime_ready: boolean;
  configured?: boolean;
  authenticated?: boolean;
  cloud_ready?: boolean;
  ego_installed?: boolean;
  ego_version?: string | null;
  gflow_cli_installed?: boolean;
  runtime_detail?: string;
  cloud_status?: {
    persistent_session?: PersistentSession | null;
    active_assignments?: number | null;
    warnings?: string[];
  };
}

export interface ComponentItem {
  id: string;
  tier: string;
  license: string;
  size_mb: number;
  description: string;
  display_name?: string;
  hw_req?: string;
  plain_func?: string;
  user_facing?: boolean;
  installed: boolean;
  legacy_present?: boolean;
  fit_status?: 'ok' | 'tight';
  fit_label?: string;
  path?: string | null;
}

export interface CloudExclusiveModelItem {
  id: string;
  display_name: string;
  hw_req: string;
  plain_func: string;
}

export interface ColabAccount {
  cli_installed: boolean;
  cli_path?: string | null;
  authenticated: boolean;
  auth_source?: string | null;
  email?: string | null;
  auth_provider?: string | null;
  expires_in?: string | null;
  balance?: number | null;
  usage_rate_per_hr?: number | null;
  active_assignments?: number | null;
  drive_mounted: boolean;
  drive_ready?: boolean;
  drive_path?: string | null;
  drive_total_bytes?: number | null;
  drive_used_bytes?: number | null;
  drive_free_bytes?: number | null;
  persistent_session?: PersistentSession | null;
  profile?: string | null;
  compute_mode?: ComputeMode;
  checked_at?: string | null;
  error?: string | null;
}

export interface FlowProfile {
  profile: string;
  is_default?: boolean;
  email?: string | null;
  authenticated?: boolean;
  cookies_present?: boolean;
  credits?: number | null;
  subscription_credits?: number | null;
  service_tier?: string | null;
  user_paygate_tier?: string | null;
  status?: string | null;
}

export interface FlowAccount {
  cli_installed: boolean;
  cli_path?: string | null;
  cli_version?: string | null;
  default_profile?: string | null;
  total_credits?: number | null;
  profiles: FlowProfile[];
  ego_installed?: boolean;
  ego_cli_installed?: boolean;
  ego_version?: string | null;
  ego_cli_path?: string | null;
  ego_app_path?: string | null;
  ego_cookies_present?: boolean;
  ego_download_url?: string;
  checked_at?: string | null;
  error?: string | null;
}

export interface LibtvAccount {
  configured: boolean;
  config_source?: string | null;
  plugin_installed?: boolean;
  mcp_url?: string;
  login_url?: string;
  gateway_ready?: boolean | null;
  authenticated: boolean;
  has_refresh_token?: boolean;
  expired?: boolean;
  expires_in?: string | null;
  nickname?: string | null;
  member_name?: string | null;
  member_effective?: boolean | null;
  service_version?: string | null;
  execution_admission?: {
    canvasRun?: boolean;
    agentStart?: boolean;
    videoSelection?: boolean;
  } | null;
  checked_at?: string | null;
  error?: string | null;
}

export interface AccountsState {
  colab: ColabAccount;
  flow: FlowAccount;
  libtv?: LibtvAccount;
}

export interface SettingsUpdate {
  proxy?: string;
  hf_mirror?: boolean;
  compute_mode?: ComputeMode;
  cloud_profile?: CloudProfile;
  cloud_drive_dir?: string;
  commercial_only?: boolean;
  models_cache?: ModelsCacheMode;
  ego_ai_site?: string;
  ego_custom_sites?: string[];
}

export interface EgoSitePreset {
  id: string;
  name: string;
  url: string;
  hint?: string;
}

export interface EgoWebState {
  installed: boolean;
  cli_installed?: boolean;
  version?: string | null;
  cookies_present?: boolean;
  download_url?: string;
  preferred_url?: string;
  presets?: EgoSitePreset[];
  custom_sites?: string[];
}

export interface CompanionWorkbenchItem {
  id: string;
  display_name: string;
  installed: boolean;
  ready: boolean;
  version?: string | null;
  plugin_dir?: string;
  photocraft_installed?: boolean;
  lightcraft_installed?: boolean;
  capabilities?: string[];
}

export type ComponentUpdateItemStatus =
  | 'updated'
  | 'skipped'
  | 'failed'
  | 'rolled_back'
  | 'rollback_failed'
  | 'review';

export interface ComponentUpdateItem {
  id: string;
  label: string;
  category?: string;
  from_version?: string | null;
  to_version?: string | null;
  status: ComponentUpdateItemStatus;
  reason?: string;
  download_bytes?: number | null;
  download_mb?: number | null;
}

export interface ComponentUpdateSummary {
  updated: number;
  skipped: number;
  failed: number;
  rolled_back: number;
  rollback_failed: number;
  review: number;
}

export interface ComponentUpdateReceipt {
  schema_version?: number;
  run_id?: string | null;
  workbench_version?: string | null;
  from_version?: string | null;
  trigger?: string | null;
  status: 'running' | 'completed' | 'partial' | 'failed';
  started_at?: number | null;
  updated_at?: number | null;
  finished_at?: number | null;
  message?: string;
  summary?: ComponentUpdateSummary;
  items?: ComponentUpdateItem[];
}

export interface UpdateFeedback {
  phase: 'checking' | 'verifying' | 'updating' | 'succeeded' | 'failed';
  status?: string;
  message: string;
  detail?: string;
  componentUpdate?: ComponentUpdateReceipt | null;
}

export interface ActiveJobSnapshot {
  job_id: string;
  operation?: string | null;
  kind?: string | null;
  item_id?: string | null;
  label?: string | null;
  state: string;
  started?: number | null;
  started_at?: number | null;
  stdout_tail?: string | null;
  stderr_tail?: string | null;
  log?: string | null;
  error?: string | null;
}

export interface AuthLoginStatus {
  provider?: LoginProvider | string;
  state?: 'starting' | 'awaiting_callback' | 'succeeded' | 'failed' | string;
  started_at?: number;
  updated_at?: number;
  finished_at?: number;
  message?: string;
  error?: string;
}

export interface WorkbenchState {
  core: {
    version: string;
    plugin_version?: string | null;
    editable_checkout?: boolean;
    releases_url?: string;
    ready: boolean;
    backends?: BackendItem[];
    release?: {
      status?: string;
      latest_tag?: string;
      url?: string;
      error?: string;
      installed_version?: string;
      finished_at?: number;
    };
    component_update?: ComponentUpdateReceipt | null;
  };
  tiers?: TierItem[];
  hardware?: HardwareProfile;
  recommendation?: SetupRecommendation;
  extensions: ExtensionItem[];
  components?: ComponentItem[];
  cloud_exclusive_models?: CloudExclusiveModelItem[];
  companions?: CompanionWorkbenchItem[];
  active_job?: ActiveJobSnapshot | null;
  cloud?: {
    ready?: boolean;
    warnings?: string[];
    capabilities?: Record<string, { cloud_ready?: boolean }>;
    persistent_session?: PersistentSession | null;
    layer1?: {
      checks?: {
        colab_cli?: boolean;
        colab_auth?: boolean;
        rclone_cli?: boolean;
        rclone_remote?: boolean;
        drive_workspace?: boolean;
      };
    };
    layer2?: {
      present?: boolean;
      cached_models?: Record<string, CachedModelItem>;
    };
    live?: {
      balance?: number | null;
      active_assignments?: number | null;
    } | null;
  };
  accounts?: AccountsState;
  auth_login?: AuthLoginStatus | null;
  ego_web?: EgoWebState;
  settings: SettingsUpdate;
}

export interface JobView {
  jobId: string;
  label: string;
  state: string;
  log: string;
  stdout?: string;
  stderr?: string;
  canCancel?: boolean;
  attachedNotice?: string;
}

export interface WorkbenchHostBridge {
  channelLabel: string;
  refreshState: (opts?: { force?: boolean; liveCloud?: boolean }) => Promise<void>;
  refreshAccounts: (target: AccountRefreshTarget) => Promise<void>;
  saveSettings: (opts: SettingsUpdate, closeDrawer?: boolean) => Promise<void>;
  startInstall: (kind: 'workbench' | 'tier' | 'extension' | 'component', itemId: string, label: string) => Promise<void>;
  uninstallExtension: (itemId: string, label: string) => Promise<void>;
  checkUpdate: () => Promise<void>;
  verifyVersions: () => Promise<void>;
  runWorkbenchUpdate: (itemId: string) => Promise<void>;
  openExternal: (url: string) => void;
  openInEgo: (url: string) => Promise<void>;
  launchLogin: (provider: LoginProvider, fallbackUrl: string) => Promise<void>;
  startPersistentCloud: () => Promise<void>;
  stopAllCloud: () => Promise<void>;
  bootstrapCloud: () => Promise<void>;
  cleanCachedModels: (opts: { key?: string; all?: boolean }) => Promise<void>;
  cancelJob: (jobId: string) => Promise<void>;
  stopPoll: () => void;
}
