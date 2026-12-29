import type {
  CanvasDoc,
  CanvasTake,
  ProjectSummary,
  ProviderItem,
  ProvidersResponse,
} from './types';

export interface ProjectsListResponse {
  active_project_id?: string | null;
  projects?: ProjectSummary[];
  media_origin?: string | null;
  error?: string;
  aborted?: boolean;
}

export interface CanvasLoadResponse {
  project?: ProjectSummary;
  canvas?: CanvasDoc;
  media_origin?: string | null;
  error?: string;
  aborted?: boolean;
}

export interface SaveProvidersResponse {
  providers?: ProviderItem[];
  uploader?: { mode?: string; url?: string };
  error?: string;
}

export interface SyncProviderResponse {
  status?: string;
  error?: string;
  results?: Array<{ count?: number; error?: string }>;
}

export interface TestProviderResponse {
  status?: string;
  catalog_ok?: boolean;
  auth_ok?: boolean | null;
  auth_model_count?: number;
  account_ok?: boolean;
  balance_points?: number;
  balance_cny?: number;
  message?: string;
  error?: string;
  auth_error?: string;
}

export interface CanvasTransport {
  mode: 'http' | 'mcp';
  getInitialData?: () => {
    projects?: ProjectsListResponse;
    providers?: ProvidersResponse;
    active_canvas?: CanvasLoadResponse | null;
  } | null;
  onExternalUpdate?: (cb: () => void) => void;
  getProjects: () => Promise<ProjectsListResponse>;
  getCanvas: (project: string) => Promise<CanvasLoadResponse>;
  getProviders: () => Promise<ProvidersResponse & { error?: string }>;
  saveProviders: (body: Record<string, unknown>) => Promise<SaveProvidersResponse>;
  syncProvider: (provider: string) => Promise<SyncProviderResponse>;
  testProvider: (provider: string) => Promise<TestProviderResponse>;
  resolveMediaUrl: (projectId: string, take: CanvasTake | null) => string | null;
  readPlaybackBlob?: (projectId: string, localPath: string, signal?: AbortSignal) => Promise<Blob | null>;
  readMediaFallback?: (projectId: string, localPath: string) => Promise<string | null>;
  openMediaExternal?: (projectId: string, localPath: string) => Promise<{ status?: string; error?: string }>;
}
