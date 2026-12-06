import { HttpClient, HttpHeaders, HttpParams } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { firstValueFrom } from 'rxjs';

export interface Link {
  code: string;
  target_url: string;
  created_at: string;
  expires_at?: string;
  disabled_at?: string;
}

export interface NewLink {
  target_url: string;
  code?: string;
  expires_at?: string;
}

interface LinkPage {
  items: Link[];
  next_after?: string;
}

@Injectable({ providedIn: 'root' })
export class LinksApi {
  private readonly http = inject(HttpClient);
  private readonly url = '/api/v1/links';

  list(token: string, after?: string): Promise<LinkPage> {
    let params = new HttpParams().set('limit', 20);
    if (after) {
      params = params.set('after', after);
    }
    return firstValueFrom(this.http.get<LinkPage>(this.url, { headers: this.headers(token), params }));
  }

  create(token: string, input: NewLink): Promise<Link> {
    return firstValueFrom(this.http.post<Link>(this.url, input, { headers: this.headers(token) }));
  }

  disable(token: string, code: string): Promise<void> {
    return firstValueFrom(this.http.delete<void>(`${this.url}/${encodeURIComponent(code)}`, {
      headers: this.headers(token),
    }));
  }

  private headers(token: string): HttpHeaders {
    return new HttpHeaders({ Authorization: `Bearer ${token}` });
  }
}
