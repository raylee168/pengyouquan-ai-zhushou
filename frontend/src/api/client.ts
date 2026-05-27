import type { Album, AnalysisResult, Plan, PlanId, Task, TokenTransaction, UploadedPhoto, UserProfile } from '../types';

async function request<T>(url: string, options?: RequestInit): Promise<T> {
  const response = await fetch(url, options);
  const text = await response.text();
  const body = text ? JSON.parse(text) : {};
  if (!response.ok) {
    throw new Error(body.detail || '请求失败');
  }
  return body as T;
}

export const api = {
  profile: () => request<{ user: UserProfile }>('/api/user/profile'),
  plans: () => request<{ plans: Plan[] }>('/api/plans'),
  upload: (files: File[]) => {
    const form = new FormData();
    files.forEach((file) => form.append('files', file));
    return request<{ task_id: string; photos: UploadedPhoto[] }>('/api/photos/upload', {
      method: 'POST',
      body: form
    });
  },
  analyze: (taskId: string) =>
    request<AnalysisResult>(`/api/tasks/${taskId}/analyze`, {
      method: 'POST'
    }),
  rewriteCopy: (taskId: string, payload: { copy_style?: string; rewrite_style?: string; location?: string }) =>
    request<{ copy_text: string; title: string; style: string }>(`/api/tasks/${taskId}/copy/rewrite`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    }),
  generate: (
    taskId: string,
    payload: {
      plan: PlanId;
      scene: string;
      mood: string;
      copy_style: string;
      location: string;
      copy_text: string;
      template_id: string;
    }
  ) =>
    request<{ task_id: string; status: string; tokens_charged: number; balance_after: number }>(
      `/api/tasks/${taskId}/generate`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
      }
    ),
  task: (taskId: string) => request<{ task: Task; albums: Album[] }>(`/api/tasks/${taskId}`),
  albums: () => request<{ albums: Album[] }>('/api/albums'),
  transactions: () => request<{ transactions: TokenTransaction[] }>('/api/token/transactions'),
  upgradeAlbum: (albumId: string) =>
    request<{ album: Album; balance_after?: number; already_hd?: boolean }>(`/api/albums/${albumId}/upgrade`, {
      method: 'POST'
    }),
  deleteAlbum: (albumId: string) =>
    request<{ ok: boolean }>(`/api/albums/${albumId}`, {
      method: 'DELETE'
    })
};

export function formatTokens(value: number): string {
  return value.toLocaleString('zh-CN');
}
