import type { Locator, Page } from '@playwright/test';
import { BasePage } from './BasePage';
import { APP_DATA_SUBDIR } from '../../src/config/appConfig';

/**
 * The library page (`/library`, also rendered at `/`).
 */
export class LibraryPage extends BasePage {
  readonly container: Locator;
  readonly header: Locator;
  readonly bookshelf: Locator;
  readonly searchInput: Locator;
  readonly clearSearchButton: Locator;
  readonly emptyState: Locator;
  readonly emptyStateImportButton: Locator;
  readonly importMenu: Locator;
  readonly localFileImportItem: Locator;

  constructor(page: Page) {
    super(page);
    this.container = page.locator('[aria-label="Your Library"]');
    this.header = page.locator('[aria-label="Library Header"]');
    this.bookshelf = page.locator('[aria-label="Bookshelf"]');
    this.searchInput = page.locator('.search-input');
    this.clearSearchButton = page.locator('[aria-label="Clear Search"]');
    this.emptyState = page.getByRole('heading', { name: 'Start your library' });
    this.emptyStateImportButton = this.bookshelf.getByRole('button', {
      name: 'Import Books',
      exact: true,
    });
    this.importMenu = page.locator('.menu-container');
    this.localFileImportItem = this.importMenu.getByRole('menuitem', { name: 'From Local File' });
  }

  async goto(): Promise<void> {
    await this.page.goto('/library');
    await this.container.waitFor({ state: 'visible' });
  }

  /**
   * All book cards currently shown in the bookshelf. Book cards are
   * `div[role="button"]`; the trailing "+" import tile is a `<button>`, so it
   * is naturally excluded.
   */
  bookCards(): Locator {
    return this.bookshelf.locator('div[role="button"]');
  }

  /**
   * Import a book file, or several, via the empty-state "Import Books" button,
   * which opens the same import menu as the library header "+" button.
   *
   * The file `<input>` is created off-DOM (see `useFileSelector.selectFileWeb`),
   * so a `filechooser` event must be awaited rather than locating an
   * `<input type="file">`.
   */
  async importBook(filePath: string | string[]): Promise<void> {
    await this.emptyStateImportButton.click();
    await this.localFileImportItem.waitFor({ state: 'visible' });

    const chooserPromise = this.page.waitForEvent('filechooser');
    await this.localFileImportItem.click();
    const chooser = await chooserPromise;
    await chooser.setFiles(filePath);
  }

  /**
   * The books in the saved library. An imported book's card shows before the
   * library is saved, so wait for the book here before loading another page.
   * The Books folder lives under APP_DATA_SUBDIR in the origin private file
   * system, or in IndexedDB where OPFS is unavailable.
   */
  savedBooks(): Promise<{ hash: string; groupName?: string }[]> {
    return this.page.evaluate(async (path): Promise<{ hash: string; groupName?: string }[]> => {
      const supportsOpfs =
        typeof FileSystemFileHandle !== 'undefined' &&
        'createWritable' in FileSystemFileHandle.prototype &&
        typeof navigator.storage?.getDirectory === 'function';
      if (supportsOpfs) {
        let root: FileSystemDirectoryHandle | undefined;
        try {
          root = await navigator.storage.getDirectory();
        } catch {
          root = undefined;
        }
        if (root) {
          try {
            const segments = path.split('/');
            const name = segments.pop()!;
            let directory = root;
            for (const segment of segments) directory = await directory.getDirectoryHandle(segment);
            const file = await (await directory.getFileHandle(name)).getFile();
            return JSON.parse(await file.text());
          } catch {
            return []; // not saved yet, or only in part
          }
        }
      }
      try {
        return await new Promise<{ hash: string; groupName?: string }[]>((resolve, reject) => {
          const open = indexedDB.open('AppFileSystem');
          open.onerror = () => reject(open.error);
          open.onsuccess = () => {
            const db = open.result;
            const transaction = db.transaction('files');
            const read = transaction.objectStore('files').get(path);
            read.onsuccess = () => resolve(JSON.parse(read.result?.content || '[]'));
            read.onerror = () => reject(read.error);
            transaction.oncomplete = () => db.close();
          };
        });
      } catch {
        return [];
      }
    }, `${APP_DATA_SUBDIR}/Books/library.json`);
  }

  async openFirstBook(): Promise<void> {
    await this.bookCards().first().click();
  }
}
