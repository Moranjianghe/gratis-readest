import { createHash } from 'node:crypto';
import { expect, test } from '../fixtures/base';
import { SAMPLE_TXT } from '../fixtures/books';
import { LibraryPage } from '../pages/LibraryPage';
import { APP_DATA_SUBDIR } from '../../src/config/appConfig';

for (const partiallyRecovered of [false, true]) {
  test(`keeps readable books visible when recovery cannot save (earlier move completed: ${partiallyRecovered})`, async ({
    page,
  }) => {
    const library = new LibraryPage(page);
    await library.goto();
    await library.importBook(SAMPLE_TXT);
    await expect(library.bookCards()).toHaveCount(1);

    const libraryPath = `${APP_DATA_SUBDIR}/Books/library.json`;
    const readBooks = () =>
      page.evaluate(async (path): Promise<{ hash: string; groupName?: string }[]> => {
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
              for (const segment of segments)
                directory = await directory.getDirectoryHandle(segment);
              const file = await (await directory.getFileHandle(name)).getFile();
              return JSON.parse(await file.text());
            } catch {
              return [];
            }
          }
        }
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
      }, libraryPath);
    await expect.poll(async () => (await readBooks()).length).toBe(1);
    const book = (await readBooks())[0]!;
    const key = 'readest.bookshelf.group-change.v1:readonly-e2e';
    const groupName = 'Recovered';
    const groupId = createHash('md5').update(groupName).digest('hex').slice(0, 7);
    await page.evaluate(
      ({ key, hash, groupId, groupName, partiallyRecovered, earlierGroupId }) => {
        if (partiallyRecovered)
          localStorage.setItem(
            key + ':earlier',
            JSON.stringify({
              account: '',
              createdAt: Date.now() - 1,
              before: [],
              after: [],
              books: [
                {
                  hash,
                  groupId: earlierGroupId,
                  groupName: 'Earlier',
                  groupUpdatedAt: Date.now() - 1,
                },
              ],
              rollback: false,
            }),
          );
        localStorage.setItem(
          key,
          JSON.stringify({
            account: '',
            createdAt: Date.now(),
            before: [],
            after: [],
            books: [{ hash, groupId, groupName, groupUpdatedAt: Date.now() }],
            rollback: false,
          }),
        );
        localStorage.setItem('readest.e2e.deny-library-write', 'true');
      },
      {
        key,
        hash: book.hash,
        groupId,
        groupName,
        partiallyRecovered,
        earlierGroupId: createHash('md5').update('Earlier').digest('hex').slice(0, 7),
      },
    );
    await page.addInitScript(
      ({ permittedWrites, libraryPath }) => {
        let writes = 0;
        const denied = (matches: boolean) =>
          matches &&
          localStorage.getItem('readest.e2e.deny-library-write') === 'true' &&
          writes++ >= permittedWrites;

        if (
          typeof FileSystemFileHandle !== 'undefined' &&
          'createWritable' in FileSystemFileHandle.prototype
        ) {
          const createWritable = FileSystemFileHandle.prototype.createWritable;
          FileSystemFileHandle.prototype.createWritable = function (...args) {
            if (denied(this.name === 'library.json' || this.name === 'library.json.bak'))
              return Promise.reject(new Error('EACCES: library is readable but not writable'));
            return createWritable.apply(this, args);
          };
        }

        const put = IDBObjectStore.prototype.put;
        IDBObjectStore.prototype.put = function (value, ...args) {
          if (denied(value?.path === libraryPath || value?.path === `${libraryPath}.bak`))
            throw new Error('EACCES: library is readable but not writable');
          return put.call(this, value, ...args);
        };
      },
      { permittedWrites: partiallyRecovered ? 2 : 0, libraryPath },
    );

    await page.reload();
    await expect(library.bookCards()).toHaveCount(1);
    await expect(library.emptyState).toHaveCount(0);
    expect(await page.evaluate((key) => localStorage.getItem(key), key)).toBeTruthy();
    const saved = await readBooks();
    expect(saved.map((b) => b.hash)).toEqual([book.hash]);
    if (partiallyRecovered) {
      expect(saved[0]?.groupName).toBe('Earlier');
      await expect(library.bookshelf.locator('[data-group-name="Earlier"]')).toBeVisible();
      expect(await page.evaluate((key) => localStorage.getItem(key + ':earlier'), key)).toBeNull();
    } else expect(saved[0]?.groupName).toBeUndefined();

    await page.evaluate(() => localStorage.removeItem('readest.e2e.deny-library-write'));
    await page.reload();
    await expect.poll(async () => (await readBooks())[0]?.groupName).toBe(groupName);
    await expect.poll(() => page.evaluate((key) => localStorage.getItem(key), key)).toBeNull();
    await expect(library.container).toBeVisible();
  });
}
