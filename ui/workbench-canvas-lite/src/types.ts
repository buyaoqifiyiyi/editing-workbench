export type NodeKind = 'asset' | 'prompt' | 'image' | 'video';
export type NodeStatus = 'ready' | 'generating' | 'error';

export interface ProjectSummary {
  id: string;
  title: string;
  dir: string;
  managed?: boolean;
  node_count: number;
  asset_count: number;
  image_count: number;
  video_count: number;
  approved_count: number;
  total_duration: number;
  preview_path?: string | null;
  created_at?: string;
  updated_at?: string;
}

export interface CanvasTake {
  local_path?: string | null;
  remote_url?: string | null;
  source?: string;
  model?: string;
  prompt?: string;
  duration?: number | null;
  resolution?: string | null;
  aspect_ratio?: string | null;
  cfr?: boolean | null;
  cost?: string | null;
  created_at?: string;
  exists?: boolean;
}

export interface CanvasNode {
  id: string;
  kind: NodeKind;
  title: string;
  source?: string;
  prompt?: string;
  model?: string;
  status: NodeStatus;
  approved: boolean;
  position: { x: number; y: number };
  takes: CanvasTake[];
  active_take: number;
  error?: string;
  updated_at?: string;
}

export interface CanvasEdge {
  id: string;
  source: string;
  target: string;
  label?: string;
}

export interface CanvasDoc {
  version: number;
  project_id: string;
  title: string;
  updated_at: string;
  nodes: CanvasNode[];
  edges: CanvasEdge[];
}

export interface ProviderItem {
  id: string;
  name: string;
  kind: 'wuwu' | 'orbis' | 'custom' | string;
  base_url: string;
  catalog_url?: string;
  protocol?: string;
  download_auth?: string;
  enabled?: boolean;
  has_api_key?: boolean;
  api_key_masked?: string;
  model_count?: number;
  models?: Array<{ id: string; display_name?: string; modality?: string }>;
}

export interface ProviderTemplate {
  id: string;
  name: string;
  kind: string;
  base_url: string;
  catalog_url?: string;
  protocol?: string;
  download_auth?: string;
  notes?: string;
}

export interface ProvidersResponse {
  providers: ProviderItem[];
  templates?: ProviderTemplate[];
  uploader?: { mode?: string; url?: string };
}
