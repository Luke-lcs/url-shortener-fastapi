import { DatePipe } from '@angular/common';
import { HttpErrorResponse } from '@angular/common/http';
import { Component, computed, inject, signal } from '@angular/core';
import { FormControl, FormGroup, ReactiveFormsModule, ValidatorFn, Validators } from '@angular/forms';
import { Link, LinksApi } from './links-api';

type Operation = 'connect' | 'create' | 'list' | 'disable';

const httpURL: ValidatorFn = control => {
  try {
    const url = new URL(control.value.trim());
    return /^https?:\/\//i.test(control.value.trim()) && url.hostname
      ? null
      : { httpURL: true };
  } catch {
    return { httpURL: true };
  }
};

@Component({
  selector: 'app-root',
  imports: [DatePipe, ReactiveFormsModule],
  templateUrl: './app.html',
})
export class App {
  private readonly api = inject(LinksApi);
  private token = '';

  readonly connected = signal(false);
  readonly pending = signal<Operation | null>(null);
  readonly busy = computed(() => this.pending() !== null);
  readonly tokenVisible = signal(false);
  readonly error = signal('');
  readonly notice = signal('');
  readonly links = signal<Link[]>([]);
  readonly nextAfter = signal<string | undefined>(undefined);
  readonly latestLink = signal<Link | undefined>(undefined);
  readonly tokenInput = new FormControl('', { nonNullable: true, validators: [Validators.required] });
  readonly form = new FormGroup({
    target_url: new FormControl('', { nonNullable: true, validators: [Validators.required, Validators.maxLength(4096), httpURL] }),
    code: new FormControl('', { nonNullable: true, validators: [Validators.pattern(/^[A-Za-z0-9_-]{4,32}$/)] }),
    expires_at: new FormControl('', { nonNullable: true }),
  });

  async connect(): Promise<void> {
    const token = this.tokenInput.value.trim();
    if (!token) return;
    await this.run('connect', async () => {
      await this.load(token);
      this.token = token;
      this.tokenInput.reset();
      this.tokenVisible.set(false);
      this.connected.set(true);
    });
  }

  toggleToken(): void {
    this.tokenVisible.update(visible => !visible);
  }

  invalidTarget(): boolean {
    const control = this.form.controls.target_url;
    return control.invalid && control.touched;
  }

  invalidCode(): boolean {
    const control = this.form.controls.code;
    return control.invalid && control.touched;
  }

  disconnect(): void {
    this.token = '';
    this.connected.set(false);
    this.tokenVisible.set(false);
    this.links.set([]);
    this.latestLink.set(undefined);
    this.nextAfter.set(undefined);
    this.form.reset();
    this.notice.set('');
    this.error.set('');
  }

  async create(): Promise<void> {
    if (this.form.invalid) {
      this.form.markAllAsTouched();
      return;
    }

    await this.run('create', async () => {
      const { target_url, code, expires_at } = this.form.getRawValue();
      const expiration = expires_at ? new Date(expires_at) : undefined;
      if (expiration && !(expiration.getTime() > Date.now())) {
        this.error.set('Escolha uma data de expiração no futuro.');
        return;
      }

      const link = await this.api.create(this.token, {
        target_url: target_url.trim(),
        code: code || undefined,
        expires_at: expiration?.toISOString(),
      });
      this.latestLink.set(link);
      this.form.reset();
      this.notice.set('Link criado.');
      await this.load(this.token);
    });
  }

  async loadMore(): Promise<void> {
    const cursor = this.nextAfter();
    if (cursor) await this.run('list', () => this.load(this.token, cursor));
  }

  async disable(link: Link): Promise<void> {
    await this.run('disable', async () => {
      await this.api.disable(this.token, link.code);
      const disabled = { ...link, disabled_at: new Date().toISOString() };
      this.links.update(items => items.map(item => item.code === link.code ? disabled : item));
      if (this.latestLink()?.code === link.code) this.latestLink.set(undefined);
      this.notice.set('Link desativado.');
    });
  }

  status(link: Link): string {
    if (link.disabled_at) return 'Desativado';
    return link.expires_at && Date.parse(link.expires_at) <= Date.now() ? 'Expirado' : 'Ativo';
  }

  shortURL(code: string): string {
    return new URL(`/r/${encodeURIComponent(code)}`, window.location.origin).href;
  }

  async copy(code: string): Promise<void> {
    try {
      await navigator.clipboard.writeText(this.shortURL(code));
      this.notice.set('URL copiada.');
    } catch {
      this.notice.set('Selecione a URL exibida e copie manualmente.');
    }
  }

  private async load(token: string, after?: string): Promise<void> {
    const page = await this.api.list(token, after);
    this.links.update(items => after ? [...items, ...page.items] : page.items);
    this.nextAfter.set(page.next_after);
  }

  private async run(operation: Operation, work: () => Promise<void>): Promise<void> {
    if (this.busy()) return;
    this.pending.set(operation);
    this.error.set('');
    this.notice.set('');
    try {
      await work();
    } catch (error) {
      if (error instanceof HttpErrorResponse && error.status === 401) {
        this.disconnect();
        this.error.set('Token inválido. Use o ADMIN_TOKEN configurado na API.');
      } else if (error instanceof HttpErrorResponse && error.status === 409) {
        this.error.set('Esse alias já está em uso.');
      } else if (error instanceof HttpErrorResponse && error.status === 400 && typeof error.error?.error === 'string') {
        this.error.set(error.error.error);
      } else {
        this.error.set('A solicitação falhou. Verifique se a API está disponível e tente novamente.');
      }
    } finally {
      this.pending.set(null);
    }
  }
}
