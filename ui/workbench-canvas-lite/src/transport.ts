import type {
  CanvasDoc,
  CanvasNode,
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

export interface CreateProjectResponse {
  project?: ProjectSummary;
  canvas?: CanvasDoc;
  error?: string;
}

export interface DeleteProjectResponse {
  deleted?: string;
  active_project_id?: string | null;
  error?: string;
}

export interface UpdateNodeResponse {
  node?: CanvasNode;
  error?: string;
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
  createProject: (title: string) => Promise<CreateProjectResponse>;
  deleteProject: (project: string) => Promise<DeleteProjectResponse>;
  getCanvas: (project: string) => Promise<CanvasLoadResponse>;
  updateNode: (body: {
    project: string;
    id: string;
    approved?: boolean;
    active_take?: number;
    x?: number;
    y?: number;
  }) => Promise<UpdateNodeResponse>;
  getProviders: () => Promise<ProvidersResponse & { error?: string }>;
  saveProviders: (body: Record<string, unknown>) => Promise<SaveProvidersResponse>;
  syncProvider: (provider: string) => Promise<SyncProviderResponse>;
  testProvider: (provider: string) => Promise<TestProviderResponse>;
  resolveMediaUrl: (projectId: string, take: CanvasTake | null) => string | null;
  readMediaFallback?: (projectId: string, localPath: string) => Promise<string | null>;
  openMediaExternal?: (projectId: string, localPath: string) => Promise<{ status?: string; error?: string }>;
}
